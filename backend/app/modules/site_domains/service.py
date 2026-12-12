"""Full domains (minegocio.com) used as the home of a plan's website and email.

A plan can live on a gon.pe subdomain, on a domain bought in the same order
(registered at Namecheap pointing to the platform nameservers), or on a domain
the customer already owns elsewhere and delegates to the platform nameservers.
An email-only plan can also use the customer's domain while its DNS stays with
them (EXTERNAL_EMAIL): they add our mail records and nothing waits for delegation.

For delegated domains the platform hosts the whole DNS zone in PowerDNS. Nothing
reaches the public internet (SSL above all) until public DNS shows the domain
delegated to the platform nameservers, so provisioning waits for that check.
"""

from collections.abc import Awaitable, Callable
from datetime import timedelta
import re

from fastapi import HTTPException, status
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import (
    DELEGATED_DOMAIN_MODES,
    DomainStatus,
    OrderStatus,
    ProvisioningJobStatus,
    SiteDomainMode,
    SubdomainStatus,
)
from app.db.base import utc_now
from app.integrations.namecheap import NamecheapClient
from app.integrations.powerdns import canonical_fqdn
from app.models.domain import Domain
from app.models.operations import ProvisioningJob
from app.models.order import Order
from app.models.service import DnsZone
from app.models.subdomain import Subdomain
from app.modules.provisioning.providers import DnsClient

NameserverResolver = Callable[[str], Awaitable[set[str] | None]]

_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD_RE = re.compile(r"^[a-z]{2,24}$")

# Orders/sites in these states still hold a full domain name.
_LIVE_SITE_STATUSES = {SubdomainStatus.RESERVED, SubdomainStatus.ACTIVE, SubdomainStatus.SUSPENDED}

# The customer can ask for a new check at most this often.
MANUAL_CHECK_INTERVAL = timedelta(seconds=30)


def _invalid(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def normalize_external_domain(raw: str) -> str:
    """Validate a domain the customer owns (any TLD, apex or deeper)."""
    domain = raw.strip().lower()
    if domain.startswith(("http://", "https://")):
        domain = domain.split("://", 1)[1]
    domain = domain.split("/", 1)[0].rstrip(".")
    if domain.startswith("www."):
        domain = domain[4:]
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or "xn--" in domain
        or not all(_LABEL_RE.match(label) for label in labels)
        or not _TLD_RE.match(labels[-1])
    ):
        raise _invalid("Nombre de dominio inválido. Escríbelo así: miempresa.com")
    base = settings.BASE_DOMAIN.strip().lower().rstrip(".")
    if domain == base or domain.endswith(f".{base}"):
        raise _invalid(f"Para usar un subdominio .{base} elige la opción de subdominio gratuito.")
    return domain


async def full_domain_in_use(db: AsyncSession, domain: str, *, customer_id) -> str | None:
    """Why `domain` cannot back a new plan order, or None if it can."""
    site = (
        await db.execute(
            select(Subdomain.id).where(
                Subdomain.fqdn == domain,
                Subdomain.deleted_at.is_(None),
                Subdomain.status.in_(_LIVE_SITE_STATUSES),
            )
        )
    ).first()
    if site is not None:
        return "Este dominio ya tiene un sitio en la plataforma."

    pending_order = (
        await db.execute(
            select(Order.id).where(
                Order.subdomain_fqdn == domain,
                Order.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN,
                Order.status == OrderStatus.PENDING_PAYMENT,
                Order.expires_at > utc_now(),
                Order.deleted_at.is_(None),
            )
        )
    ).first()
    if pending_order is not None:
        return "Este dominio ya tiene un pedido en curso."

    # A domain bought here by another customer stays theirs.
    other_owner = (
        await db.execute(
            select(Domain.id).where(
                Domain.domain_name == domain,
                Domain.customer_id != customer_id,
                Domain.status.in_({DomainStatus.PAID, DomainStatus.REGISTERING, DomainStatus.ACTIVE}),
            )
        )
    ).first()
    if other_owner is not None:
        return "Este dominio pertenece a otro cliente de la plataforma."
    return None


# --- Delegation ---------------------------------------------------------------

_DOH_ENDPOINTS = (
    "https://cloudflare-dns.com/dns-query",
    "https://dns.google/resolve",
)


async def resolve_public_nameservers(
    domain: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> set[str] | None:
    """NS records public resolvers return for `domain`.

    Returns the set only when every resolver that answered agrees; None when no
    resolver answered or they disagree (propagation in progress).
    """
    answers: list[set[str]] = []
    async with httpx.AsyncClient(timeout=8.0, transport=transport) as client:
        for url in _DOH_ENDPOINTS:
            try:
                resp = await client.get(
                    url,
                    params={"name": domain, "type": "NS"},
                    headers={"Accept": "application/dns-json"},
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
            except (httpx.HTTPError, ValueError):
                continue
            if data.get("Status") != 0:
                answers.append(set())
                continue
            answers.append({
                canonical_fqdn(str(a.get("data", "")))
                for a in (data.get("Answer") or [])
                if a.get("type") == 2 and a.get("data")
            })
    if not answers or any(a != answers[0] for a in answers):
        return None
    return answers[0]


async def ensure_site_zone(db: AsyncSession, powerdns: DnsClient, site: Subdomain) -> DnsZone:
    """Create the PowerDNS zone of a full domain (and its DB row) if missing."""
    zone_name = canonical_fqdn(site.fqdn)
    await powerdns.ensure_zone(zone_name)
    zone = (await db.execute(select(DnsZone).where(DnsZone.zone_name == zone_name))).scalar_one_or_none()
    if zone is None:
        zone = DnsZone(zone_name=zone_name, serial=1)
        db.add(zone)
        await db.flush()
    return zone


def delegation_matches(found: set[str] | None, expected: list[str]) -> bool:
    """Every nameserver public DNS shows is one of ours (a subset is fine, e.g. 2 of Linode's 5)."""
    return bool(found) and found <= set(expected)


async def check_site_delegation(
    db: AsyncSession,
    *,
    site: Subdomain,
    powerdns: DnsClient,
    resolver: NameserverResolver,
) -> bool:
    """Record whether `site` is delegated to the platform nameservers."""
    if site.domain_mode not in DELEGATED_DOMAIN_MODES:
        return True  # gon.pe subdomains and email-only domains need no delegation
    if site.delegation_verified_at is not None:
        return True

    # The zone must exist before delegation, or our nameservers would refuse queries.
    await ensure_site_zone(db, powerdns, site)
    expected = powerdns.config.platform_nameservers
    found = await resolver(site.fqdn)
    now = utc_now()
    site.delegation_checked_at = now
    if delegation_matches(found, expected):
        site.delegation_verified_at = now
        site.delegation_last_result = "OK"
        return True
    if found is None:
        site.delegation_last_result = "Los DNS públicos todavía no responden de forma consistente."
    elif not found:
        site.delegation_last_result = "El dominio no tiene servidores DNS publicados."
    else:
        shown = ", ".join(sorted(ns.rstrip(".") for ns in found))[:200]
        site.delegation_last_result = f"Servidores DNS actuales: {shown}"
    return False


def site_ready_for_provisioning(site: Subdomain | None) -> bool:
    if site is None:
        return False
    return site.domain_mode not in DELEGATED_DOMAIN_MODES or site.delegation_verified_at is not None


async def point_own_domain_to_platform(
    db: AsyncSession,
    *,
    site: Subdomain,
    namecheap: NamecheapClient | None,
    powerdns: DnsClient,
) -> bool:
    """Switch the nameservers of a domain the customer bought here (alone) to ours.

    The domain sits in our Namecheap account, so the customer cannot change its
    nameservers themselves. Done once; returns True when the switch happened now.
    """
    if namecheap is None or site.domain_mode != SiteDomainMode.EXTERNAL_DOMAIN:
        return False
    if site.delegation_verified_at is not None:
        return False
    domain = (
        await db.execute(
            select(Domain)
            .where(
                Domain.domain_name == site.fqdn,
                Domain.customer_id == site.customer_id,
                Domain.status == DomainStatus.ACTIVE,
                Domain.nameservers_set_at.is_(None),
            )
            .order_by(Domain.registered_at.desc().nulls_last())
            .limit(1)
        )
    ).scalar_one_or_none()
    if domain is None:
        return False
    # The zone must answer before the registry points at our nameservers.
    await ensure_site_zone(db, powerdns, site)
    await namecheap.set_custom_nameservers(site.fqdn, powerdns.config.platform_nameservers)
    domain.nameservers_set_at = utc_now()
    site.delegation_last_result = "Apuntamos tu dominio a nuestros DNS; falta que se propague (hasta 24 h)."
    return True


async def waiting_jobs_for_site(db: AsyncSession, site: Subdomain) -> list[ProvisioningJob]:
    """Initial jobs confirmed by the customer but held back until delegation."""
    stmt = (
        select(ProvisioningJob)
        .join(Order, Order.id == ProvisioningJob.order_id)
        .where(
            Order.subdomain_id == site.id,
            Order.status == OrderStatus.PROVISIONING,
            ProvisioningJob.job_type == "INITIAL_PROVISION",
            ProvisioningJob.status == ProvisioningJobStatus.QUEUED,
            ProvisioningJob.attempts == 0,
        )
    )
    return list((await db.execute(stmt)).scalars().all())


async def process_pending_delegations(
    db: AsyncSession,
    *,
    powerdns: DnsClient,
    resolver: NameserverResolver,
    dispatch: Callable[[ProvisioningJob], Awaitable[None]] | None = None,
    namecheap: NamecheapClient | None = None,
    batch_limit: int = 25,
) -> dict[str, int]:
    """Check full-domain sites still waiting for delegation; start their jobs once delegated."""
    counts = {"checked": 0, "verified": 0, "dispatched": 0, "errors": 0}
    stmt = (
        select(Subdomain)
        .where(
            Subdomain.domain_mode.in_(DELEGATED_DOMAIN_MODES),
            Subdomain.delegation_verified_at.is_(None),
            Subdomain.deleted_at.is_(None),
            Subdomain.status.in_(_LIVE_SITE_STATUSES),
        )
        .order_by(Subdomain.delegation_checked_at.asc().nulls_first())
        .limit(batch_limit)
    )
    sites = (await db.execute(stmt)).scalars().all()
    for site in sites:
        if site.domain_mode == SiteDomainMode.REGISTER_DOMAIN and not await _registered_domain_active(db, site):
            continue  # Nothing to delegate until the registration completes.
        counts["checked"] += 1
        try:
            await point_own_domain_to_platform(db, site=site, namecheap=namecheap, powerdns=powerdns)
            verified = await check_site_delegation(db, site=site, powerdns=powerdns, resolver=resolver)
        except Exception as exc:  # one broken zone must not stop the batch
            site.delegation_checked_at = utc_now()
            site.delegation_last_result = f"Error al verificar: {str(exc)[:200]}"
            counts["errors"] += 1
            await db.commit()
            continue
        await db.commit()
        if verified:
            counts["verified"] += 1
            if dispatch is not None:
                for job in await waiting_jobs_for_site(db, site):
                    await dispatch(job)
                    counts["dispatched"] += 1
                await db.commit()
    return counts


async def _registered_domain_active(db: AsyncSession, site: Subdomain) -> bool:
    row = (
        await db.execute(
            select(Domain.status)
            .join(Order, Order.id == Domain.order_id)
            .where(Order.subdomain_id == site.id)
        )
    ).first()
    return row is not None and row[0] == DomainStatus.ACTIVE
