"""Business email on any domain: the DNS records it needs and their public check.

When the platform hosts the domain's zone (gon.pe subdomains and delegated
domains) provisioning writes MX, SPF, DKIM and DMARC itself. When the customer
keeps their own DNS (EXTERNAL_EMAIL) they copy those records into their DNS
provider, and we check public DNS until all four show up.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
import re

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ServiceStatus, SiteDomainMode
from app.db.base import utc_now
from app.integrations.powerdns import canonical_fqdn
from app.models.service import EmailDomain, EmailService
from app.models.subdomain import Subdomain

RecordResolver = Callable[[str, str], Awaitable[list[str] | None]]

# The customer can ask for a new check at most this often.
MANUAL_CHECK_INTERVAL = timedelta(seconds=30)

_DOH_ENDPOINTS = (
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/resolve",
)
_DNS_TYPE_CODES = {"MX": 15, "TXT": 16}
_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')


@dataclass(frozen=True)
class EmailDnsRecord:
    key: str  # MX / SPF / DKIM / DMARC
    record_type: str  # MX / TXT
    host: str  # what to type in a DNS panel: "@", "_dmarc", "dkim._domainkey"
    name: str  # full name, no trailing dot
    value: str
    priority: int | None = None


def _txt_value(data: str) -> str:
    """A DoH TXT answer ('"v=spf1 ..." "more"') as one plain string."""
    parts = _QUOTED.findall(data)
    return "".join(parts) if parts else data.strip()


async def resolve_public_records(
    name: str, record_type: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> list[str] | None:
    """MX/TXT answers from public resolvers; [] if the name has none, None if none answered."""
    code = _DNS_TYPE_CODES[record_type]
    async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
        for url in _DOH_ENDPOINTS:
            try:
                resp = await client.get(
                    url,
                    params={"name": name, "type": record_type},
                    headers={"Accept": "application/dns-json"},
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
            except (httpx.HTTPError, ValueError):
                continue
            if data.get("Status") == 3:  # NXDOMAIN
                return []
            if data.get("Status") != 0:
                continue
            answers = [str(a.get("data", "")) for a in (data.get("Answer") or []) if a.get("type") == code]
            if record_type == "TXT":
                return [_txt_value(a) for a in answers]
            return [a.strip() for a in answers]
    return None


def _dkim_key(dkim_txt: str | None) -> str | None:
    if not dkim_txt:
        return None
    match = re.search(r"p=([A-Za-z0-9+/=]+)", dkim_txt.replace(" ", ""))
    return match.group(1) if match else None


def expected_email_records(domain: str, email_domain: EmailDomain, dns_config) -> list[EmailDnsRecord]:
    """The four records the domain needs for our mail server, as a DNS panel asks for them."""
    mail_host = canonical_fqdn(dns_config.MAIL_PRIMARY_HOSTNAME).rstrip(".")
    ip = dns_config.VPS2_PUBLIC_IPV4
    records = [
        EmailDnsRecord("MX", "MX", "@", domain, mail_host, priority=10),
        EmailDnsRecord("SPF", "TXT", "@", domain, f"v=spf1 mx ip4:{ip} -all"),
    ]
    if email_domain.dkim_public_key:
        selector = email_domain.dkim_selector
        records.append(
            EmailDnsRecord(
                "DKIM", "TXT", f"{selector}._domainkey", f"{selector}._domainkey.{domain}", email_domain.dkim_public_key
            )
        )
    records.append(
        EmailDnsRecord("DMARC", "TXT", "_dmarc", f"_dmarc.{domain}", "v=DMARC1; p=quarantine; adkim=r; aspf=r")
    )
    return records


def _spf_allows_us(records: list[str], *, ip: str, mail_host: str, mx_ok: bool) -> bool:
    for record in records:
        tokens = record.lower().split()
        if not tokens or tokens[0] != "v=spf1":
            continue
        if f"ip4:{ip}" in tokens or f"a:{mail_host}" in tokens or f"+ip4:{ip}" in tokens:
            return True
        if mx_ok and ("mx" in tokens or "+mx" in tokens):
            return True
    return False


async def check_email_dns(
    email_domain: EmailDomain,
    *,
    dns_config,
    resolver: RecordResolver,
) -> bool:
    """Check the domain's mail records in public DNS. Returns True when all four are right.

    A lookup no resolver answered leaves that record's previous state as it was.
    """
    domain = email_domain.domain_name
    mail_host = canonical_fqdn(dns_config.MAIL_PRIMARY_HOSTNAME)
    ip = dns_config.VPS2_PUBLIC_IPV4
    mx = await resolver(domain, "MX")
    root_txt = await resolver(domain, "TXT")
    dkim = await resolver(f"{email_domain.dkim_selector}._domainkey.{domain}", "TXT")
    dmarc = await resolver(f"_dmarc.{domain}", "TXT")
    if mx is None and root_txt is None and dkim is None and dmarc is None:
        raise RuntimeError("Los DNS públicos no respondieron.")

    if mx is not None:
        email_domain.mx_verified = any(
            canonical_fqdn(answer.split()[-1]) == mail_host for answer in mx if answer.split()
        )
    if root_txt is not None:
        email_domain.spf_verified = _spf_allows_us(
            root_txt, ip=ip, mail_host=mail_host.rstrip("."), mx_ok=email_domain.mx_verified
        )
    key = _dkim_key(email_domain.dkim_public_key)
    if dkim is not None:
        email_domain.dkim_verified = bool(key) and any(_dkim_key(answer) == key for answer in dkim)
    if dmarc is not None:
        email_domain.dmarc_verified = any(answer.strip().lower().startswith("v=dmarc1") for answer in dmarc)
    email_domain.dns_checked_at = utc_now()
    return all_records_verified(email_domain)


def all_records_verified(email_domain: EmailDomain) -> bool:
    return (
        email_domain.mx_verified
        and email_domain.spf_verified
        and email_domain.dkim_verified
        and email_domain.dmarc_verified
    )


async def process_customer_email_dns(
    db: AsyncSession,
    *,
    dns_config,
    resolver: RecordResolver,
    batch_limit: int = 25,
) -> dict[str, int]:
    """Check domains whose DNS the customer keeps until their four mail records show up."""
    counts = {"checked": 0, "verified": 0, "errors": 0}
    stmt = (
        select(EmailDomain)
        .join(EmailService, EmailService.id == EmailDomain.email_service_id)
        .join(Subdomain, Subdomain.id == EmailService.subdomain_id)
        .where(
            Subdomain.domain_mode == SiteDomainMode.EXTERNAL_EMAIL,
            EmailService.deleted_at.is_(None),
            EmailService.status == ServiceStatus.ACTIVE,
            EmailDomain.dkim_public_key.is_not(None),
            or_(
                EmailDomain.mx_verified.is_(False),
                EmailDomain.spf_verified.is_(False),
                EmailDomain.dkim_verified.is_(False),
                EmailDomain.dmarc_verified.is_(False),
            ),
        )
        .order_by(EmailDomain.dns_checked_at.asc().nulls_first())
        .limit(batch_limit)
    )
    for email_domain in (await db.execute(stmt)).scalars().all():
        counts["checked"] += 1
        try:
            if await check_email_dns(email_domain, dns_config=dns_config, resolver=resolver):
                counts["verified"] += 1
        except Exception:  # one domain must not stop the batch
            email_domain.dns_checked_at = utc_now()
            counts["errors"] += 1
        await db.commit()
    return counts
