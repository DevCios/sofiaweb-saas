import asyncio
from typing import Any

import httpx

from app.integrations.linode_dns.config import LinodeDNSConfig, get_linode_dns_config
from app.integrations.linode_dns.exceptions import LinodeDNSAPIError, LinodeDNSConfigError
from app.integrations.powerdns.client import canonical_fqdn


class LinodeDNSClient:
    """Linode DNS API adapter exposing the same record interface as PowerDNS."""

    def __init__(
        self,
        config: LinodeDNSConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_linode_dns_config()
        self._transport = transport
        self._domain_id: int | None = self.config.LINODE_DOMAIN_ID or None
        self._domain_id_validated = False

    def _headers(self) -> dict[str, str]:
        token = self.config.LINODE_API_TOKEN.strip()
        if not token:
            raise LinodeDNSConfigError("LINODE_API_TOKEN no está configurado para DNS_PROVIDER=linode.")
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.LINODE_DNS_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            response = await client.request(
                method,
                path,
                headers=self._headers(),
                params=params,
                json=payload,
            )
        if not 200 <= response.status_code < 300:
            detail = response.text[:300]
            raise LinodeDNSAPIError(
                f"Linode DNS {method} {path} falló HTTP {response.status_code}: {detail}",
                status_code=response.status_code,
            )
        if not response.content:
            return {}
        return response.json()

    async def _get_domain_id(self) -> int:
        if self._domain_id is not None:
            if not self._domain_id_validated:
                domain = await self._request("GET", f"/domains/{self._domain_id}")
                actual_name = str(domain.get("domain", "")).rstrip(".").lower()
                expected_name = self.config.LINODE_DOMAIN_NAME.rstrip(".").lower()
                if actual_name != expected_name:
                    raise LinodeDNSConfigError(
                        f"LINODE_DOMAIN_ID {self._domain_id} corresponde a '{actual_name}', "
                        f"pero LINODE_DOMAIN_NAME es '{expected_name}'."
                    )
                self._domain_id_validated = True
            return self._domain_id
        page = 1
        while True:
            result = await self._request(
                "GET", "/domains", params={"page": page, "page_size": 500}
            )
            for domain in result.get("data", []):
                actual_name = str(domain.get("domain", "")).rstrip(".").lower()
                expected_name = self.config.LINODE_DOMAIN_NAME.rstrip(".").lower()
                if actual_name == expected_name:
                    self._domain_id = int(domain["id"])
                    self._domain_id_validated = True
                    return self._domain_id
            if page >= int(result.get("pages", 1)):
                break
            page += 1
        raise LinodeDNSAPIError(
            f"No se encontró la zona {self.config.LINODE_DOMAIN_NAME} en Linode.",
            status_code=404,
        )

    def _relative_name(self, name: str) -> str:
        fqdn = canonical_fqdn(name).lower()
        zone = self.config.canonical_zone.lower()
        if fqdn == zone:
            return ""
        suffix = f".{zone}"
        if not fqdn.endswith(suffix):
            raise ValueError(f"El nombre DNS {fqdn} está fuera de la zona {zone}.")
        return fqdn[: -len(suffix)]

    def _absolute_name(self, relative_name: str | None) -> str:
        relative = (relative_name or "").strip().rstrip(".")
        if not relative:
            return self.config.canonical_zone.lower()
        return canonical_fqdn(f"{relative}.{self.config.LINODE_DOMAIN_NAME}").lower()

    async def _list_records(self, domain_id: int) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        page = 1
        while True:
            result = await self._request(
                "GET",
                f"/domains/{domain_id}/records",
                params={"page": page, "page_size": 500},
            )
            records.extend(result.get("data", []))
            if page >= int(result.get("pages", 1)):
                return records
            page += 1

    @staticmethod
    def _payload(record_type: str, relative_name: str, content: str, ttl: int) -> dict[str, Any]:
        rtype = record_type.upper()
        payload: dict[str, Any] = {
            "type": rtype,
            "name": relative_name,
            "ttl_sec": ttl,
        }
        if rtype == "MX":
            preference, _, target = content.strip().partition(" ")
            if not target or not preference.isdigit():
                raise ValueError(f"Contenido MX inválido: {content}")
            payload.update({"target": target.rstrip("."), "priority": int(preference)})
        elif rtype in {"A", "AAAA", "CNAME", "TXT", "NS", "SRV", "CAA"}:
            payload["target"] = content.strip().strip('"')
        else:
            raise ValueError(f"Tipo DNS no admitido por Linode: {rtype}")
        return payload

    async def upsert_record(
        self,
        *,
        name: str,
        record_type: str,
        content: str,
        ttl: int = 300,
    ) -> dict[str, Any]:
        return (await self.upsert_records([
            {"name": name, "record_type": record_type, "content": content, "ttl": ttl}
        ]))[0]

    async def upsert_records(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """List the zone once, then apply independent RRset changes concurrently."""
        if not records:
            return []
        domain_id = await self._get_domain_id()
        current = await self._list_records(domain_id)
        operations: list[tuple[str, str, dict[str, Any]]] = []
        results: list[dict[str, Any]] = []
        for item in records:
            name = str(item["name"])
            rtype = str(item["record_type"]).upper()
            content = str(item["content"])
            ttl = int(item.get("ttl", 300))
            relative_name = self._relative_name(name)
            existing = next((
                record for record in current
                if str(record.get("type", "")).upper() == rtype
                and (record.get("name") or "").rstrip(".").lower()
                == relative_name.rstrip(".").lower()
            ), None)
            payload = self._payload(rtype, relative_name, content, ttl)
            if existing:
                method, path = "PUT", f"/domains/{domain_id}/records/{existing['id']}"
            else:
                method, path = "POST", f"/domains/{domain_id}/records"
            operations.append((method, path, payload))
            results.append({"name": canonical_fqdn(name), "type": rtype, "ttl": ttl, "content": content})
        await asyncio.gather(*(
            self._request(method, path, payload=payload)
            for method, path, payload in operations
        ))
        return results

    async def verify_records_exist(self, expected: list[tuple[str, str]]) -> dict[str, Any]:
        domain_id = await self._get_domain_id()
        records = await self._list_records(domain_id)
        present = {
            (self._absolute_name(record.get("name")), str(record.get("type", "")).upper())
            for record in records
        }
        missing = [
            f"{canonical_fqdn(name)} {record_type.upper()}"
            for name, record_type in expected
            if (canonical_fqdn(name).lower(), record_type.upper()) not in present
        ]
        return {"verified": not missing, "missing": missing}
