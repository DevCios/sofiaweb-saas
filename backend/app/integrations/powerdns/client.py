import asyncio
from typing import Any

import httpx

from app.integrations.powerdns.config import PowerDnsConfig, get_powerdns_config
from app.integrations.powerdns.exceptions import PowerDnsAPIError, PowerDnsConfigError


def canonical_fqdn(name: str) -> str:
    cleaned = name.strip().lower()
    return cleaned if cleaned.endswith(".") else f"{cleaned}."


def format_txt_content(value: str) -> str:
    """Quote and split TXT content into <=255-byte chunks per DNS RFC rules."""
    raw = value.strip()
    if raw.startswith('"') and raw.endswith('"') and len(raw) <= 255:
        return raw
    unquoted = raw.strip('"')
    chunks = [unquoted[i : i + 250] for i in range(0, len(unquoted), 250)] or [""]
    return " ".join(f'"{chunk}"' for chunk in chunks)


class PowerDnsClient:
    """PowerDNS Authoritative HTTP API v1 client (WireGuard-only)."""

    def __init__(
        self,
        config: PowerDnsConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_powerdns_config()
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        api_key = self.config.POWERDNS_API_KEY.strip()
        if not api_key:
            raise PowerDnsConfigError("POWERDNS_API_KEY no está configurada.")
        return {
            "X-API-Key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _zone_url(self, zone: str | None) -> str:
        return f"/servers/{self.config.POWERDNS_SERVER_ID}/zones/{canonical_fqdn(zone or self.config.canonical_zone)}"

    async def patch_rrsets(self, rrsets: list[dict[str, Any]], *, zone: str | None = None) -> None:
        url = self._zone_url(zone)
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.POWERDNS_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.patch(url, headers=self._headers(), json={"rrsets": rrsets})
            if resp.status_code not in (200, 204):
                raise PowerDnsAPIError(
                    f"PowerDNS PATCH falló con HTTP {resp.status_code}: {resp.text[:200]}",
                    status_code=resp.status_code,
                )
            # Trigger immediate AXFR NOTIFY to secondary DNS so new subdomains propagate before ACME/SSL.
            try:
                await client.put(f"{url}/notify", headers=self._headers())
            except httpx.HTTPError:
                pass

    async def ensure_zone(self, zone: str) -> bool:
        """Create a native-primary zone served by the platform nameservers if missing.

        Returns True when the zone was created now. The NOTIFY that follows lets
        the secondary pick the zone up (autosecondary on VPS1).
        """
        name = canonical_fqdn(zone)
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.POWERDNS_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.get(self._zone_url(name), headers=self._headers())
            if resp.status_code == 200:
                return False
            if resp.status_code not in (404, 422):
                raise PowerDnsAPIError(
                    f"PowerDNS GET zone {name} falló con HTTP {resp.status_code}",
                    status_code=resp.status_code,
                )
            created = await client.post(
                f"/servers/{self.config.POWERDNS_SERVER_ID}/zones",
                headers=self._headers(),
                json={
                    "name": name,
                    "kind": "Master",
                    "nameservers": self.config.platform_nameservers,
                    "soa_edit_api": "DEFAULT",
                },
            )
            if created.status_code == 409:
                return False
            if created.status_code not in (200, 201):
                raise PowerDnsAPIError(
                    f"PowerDNS no pudo crear la zona {name}: HTTP {created.status_code} {created.text[:200]}",
                    status_code=created.status_code,
                )
            try:
                await client.put(f"{self._zone_url(name)}/notify", headers=self._headers())
            except httpx.HTTPError:
                pass
            return True

    async def get_zone(self, zone: str | None = None) -> dict[str, Any]:
        url = self._zone_url(zone)
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.POWERDNS_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.get(url, headers=self._headers())
            if resp.status_code != 200:
                raise PowerDnsAPIError(
                    f"PowerDNS GET zone falló con HTTP {resp.status_code}",
                    status_code=resp.status_code,
                )
            return resp.json()

    async def upsert_record(
        self,
        *,
        name: str,
        record_type: str,
        content: str,
        ttl: int = 300,
        zone: str | None = None,
    ) -> dict[str, Any]:
        return (await self.upsert_records([
            {"name": name, "record_type": record_type, "content": content, "ttl": ttl}
        ], zone=zone))[0]

    async def upsert_records(
        self, records: list[dict[str, Any]], *, zone: str | None = None
    ) -> list[dict[str, Any]]:
        """Replace multiple independent RRsets in one authoritative DNS API request."""
        rrsets: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        for record in records:
            fqdn = canonical_fqdn(str(record["name"]))
            rtype = str(record["record_type"]).upper()
            content = str(record["content"])
            ttl = int(record.get("ttl", 300))
            formatted = format_txt_content(content) if rtype == "TXT" else content
            rrsets.append({
                "name": fqdn,
                "type": rtype,
                "ttl": ttl,
                "changetype": "REPLACE",
                "records": [{"content": formatted, "disabled": False}],
            })
            results.append({"name": fqdn, "type": rtype, "ttl": ttl, "content": formatted})
        if rrsets:
            await self.patch_rrsets(rrsets, zone=zone)
        return results

    async def delete_record(self, *, name: str, record_type: str, zone: str | None = None) -> None:
        rrset = {
            "name": canonical_fqdn(name),
            "type": record_type.upper(),
            "changetype": "DELETE",
        }
        await self.patch_rrsets([rrset], zone=zone)

    async def verify_records_exist(
        self, expected: list[tuple[str, str]], *, zone: str | None = None
    ) -> dict[str, Any]:
        zone_data = await self.get_zone(zone)
        present = {
            (r["name"].lower(), r["type"].upper())
            for r in (zone_data.get("rrsets") or [])
            if r.get("records")
        }
        missing = [
            f"{canonical_fqdn(name)} {rtype.upper()}"
            for name, rtype in expected
            if (canonical_fqdn(name), rtype.upper()) not in present
        ]
        return {"verified": len(missing) == 0, "missing": missing}

    async def wait_for_public_a_record(
        self,
        *,
        fqdn: str,
        expected_ip: str,
        timeout_seconds: float = 180.0,
        poll_interval_seconds: float = 10.0,
    ) -> bool:
        if self._transport is not None:  # tests: no public DNS
            return True
        return await wait_for_public_a_record(
            fqdn=fqdn,
            expected_ip=expected_ip,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )


async def wait_for_public_a_record(
    *,
    fqdn: str,
    expected_ip: str,
    timeout_seconds: float = 180.0,
    poll_interval_seconds: float = 10.0,
) -> bool:
    """Waits until public DNS resolvers (Cloudflare + Google DoH) serve A <fqdn> -> expected_ip.

    Prevents calling ACME/Let's Encrypt before external DNS (e.g. Linode NS) propagates,
    which would otherwise poison ACME/local resolvers with a cached NXDOMAIN.
    """
    if not expected_ip or expected_ip in ("0.0.0.0", "127.0.0.1"):
        return True

    domain = fqdn.strip().lower().rstrip(".")
    doh_endpoints = (
        ("https://cloudflare-dns.com/dns-query", {"name": domain, "type": "A"}),
        ("https://dns.google/resolve", {"name": domain, "type": "A"}),
    )
    deadline = asyncio.get_running_loop().time() + timeout_seconds

    async with httpx.AsyncClient(timeout=8.0) as client:
        while True:
            resolved_all = True
            for url, params in doh_endpoints:
                try:
                    resp = await client.get(
                        url,
                        params=params,
                        headers={"Accept": "application/dns-json"},
                    )
                    if resp.status_code != 200:
                        resolved_all = False
                        continue
                    data = resp.json()
                    answers = data.get("Answer") or []
                    ips = {
                        str(ans.get("data", "")).strip()
                        for ans in answers
                        if ans.get("type") == 1
                    }
                    if expected_ip not in ips:
                        resolved_all = False
                except Exception:
                    resolved_all = False

            if resolved_all:
                return True
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(poll_interval_seconds, remaining))
