from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_customer
from app.core.config import settings
from app.core.enums import DELEGATED_DOMAIN_MODES, DomainStatus, OrderStatus, SiteDomainMode, SubdomainStatus
from app.db.base import utc_now
from app.db.session import get_db
from app.integrations.namecheap import NamecheapClient
from app.models.domain import Domain
from app.models.order import Order
from app.models.subdomain import Subdomain
from app.models.user import Customer
from app.modules.domains.router import get_namecheap_client
from app.modules.provisioning.providers import DnsClient, get_dns_client
from app.modules.provisioning.queue import enqueue_provisioning_job
from app.modules.site_domains.service import (
    MANUAL_CHECK_INTERVAL,
    NameserverResolver,
    waiting_jobs_for_site,
    check_site_delegation,
    point_own_domain_to_platform,
    resolve_public_nameservers,
)

router = APIRouter(tags=["Dominios del sitio"])


def get_nameserver_resolver() -> NameserverResolver:
    return resolve_public_nameservers


class SiteDomainOut(BaseModel):
    id: UUID
    fqdn: str
    domain_mode: SiteDomainMode
    status: SubdomainStatus
    # Nameservers the customer must set at their registrar (no trailing dot).
    expected_nameservers: list[str]
    delegation_verified_at: datetime | None
    delegation_checked_at: datetime | None
    delegation_last_result: str | None
    order_id: UUID | None
    order_status: OrderStatus | None
    # Only for domains bought with the plan.
    registration_status: DomainStatus | None


async def _site_out(db: AsyncSession, site: Subdomain, dns: DnsClient) -> SiteDomainOut:
    order = (
        await db.execute(
            select(Order).where(Order.subdomain_id == site.id).order_by(Order.created_at.desc())
        )
    ).scalars().first()
    registration_status = None
    if order is not None and order.domain_mode == SiteDomainMode.REGISTER_DOMAIN:
        registration_status = (
            await db.execute(select(Domain.status).where(Domain.order_id == order.id))
        ).scalar_one_or_none()
    return SiteDomainOut(
        id=site.id,
        fqdn=site.fqdn,
        domain_mode=site.domain_mode,
        status=site.status,
        expected_nameservers=[ns.rstrip(".") for ns in dns.config.platform_nameservers],
        delegation_verified_at=site.delegation_verified_at,
        delegation_checked_at=site.delegation_checked_at,
        delegation_last_result=site.delegation_last_result,
        order_id=order.id if order else None,
        order_status=order.status if order else None,
        registration_status=registration_status,
    )


@router.get("/site-domains/me", response_model=list[SiteDomainOut])
async def list_my_site_domains(
    customer: Customer = Depends(get_current_customer),
    dns: DnsClient = Depends(get_dns_client),
    db: AsyncSession = Depends(get_db),
) -> list[SiteDomainOut]:
    """The customer's domains delegated to the platform nameservers (zone hosted by us)."""
    sites = (
        await db.execute(
            select(Subdomain)
            .where(
                Subdomain.customer_id == customer.id,
                Subdomain.domain_mode.in_(DELEGATED_DOMAIN_MODES),
                Subdomain.deleted_at.is_(None),
            )
            .order_by(Subdomain.created_at.desc())
        )
    ).scalars().all()
    return [await _site_out(db, s, dns) for s in sites]


@router.post("/site-domains/{site_id}/check", response_model=SiteDomainOut)
async def check_my_site_domain(
    site_id: UUID,
    customer: Customer = Depends(get_current_customer),
    dns: DnsClient = Depends(get_dns_client),
    resolver: NameserverResolver = Depends(get_nameserver_resolver),
    namecheap: NamecheapClient = Depends(get_namecheap_client),
    db: AsyncSession = Depends(get_db),
) -> SiteDomainOut:
    """Checks now whether the domain points at the platform nameservers."""
    site = (
        await db.execute(
            select(Subdomain).where(
                Subdomain.id == site_id,
                Subdomain.customer_id == customer.id,  # anti-IDOR
                Subdomain.domain_mode.in_(DELEGATED_DOMAIN_MODES),
                Subdomain.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if site is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dominio no encontrado.")
    if site.status == SubdomainStatus.RELEASED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Este dominio ya no está activo.")

    last = site.delegation_checked_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    recently_checked = last is not None and utc_now() - last < MANUAL_CHECK_INTERVAL
    if site.delegation_verified_at is None and not recently_checked:
        try:
            await point_own_domain_to_platform(
                db,
                site=site,
                namecheap=namecheap if namecheap.config.is_configured else None,
                powerdns=dns,
            )
            verified = await check_site_delegation(db, site=site, powerdns=dns, resolver=resolver)
        except Exception:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="No se pudo verificar el dominio en este momento. Intenta en unos minutos.",
            ) from None
        await db.commit()
        if verified and settings.CELERY_AUTO_DISPATCH:
            for job in await waiting_jobs_for_site(db, site):
                task_id = await enqueue_provisioning_job(job.id)
                if task_id:
                    job.celery_task_id = task_id
            await db.commit()
    return await _site_out(db, site, dns)
