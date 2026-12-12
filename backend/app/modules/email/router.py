from datetime import timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, get_current_customer, get_current_user
from app.core.enums import ServiceStatus, SiteDomainMode
from app.db.base import utc_now
from app.db.session import get_db
from app.models.service import EmailAlias, EmailDomain, EmailService, Mailbox
from app.models.subdomain import Subdomain
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.email.schemas import EmailDnsOut, EmailDnsRecordOut, MailboxCreateRequest
from app.modules.email.service import (
    MANUAL_CHECK_INTERVAL,
    RecordResolver,
    all_records_verified,
    check_email_dns,
    expected_email_records,
    resolve_public_records,
)
from app.modules.provisioning.providers import (
    DnsClient,
    ProvisioningProviders,
    get_dns_client,
    get_provisioning_providers,
)
from app.modules.provisioning.schemas import MailboxOut

router = APIRouter(tags=["Correo"])


def get_record_resolver() -> RecordResolver:
    return resolve_public_records


async def _load_owned(
    db: AsyncSession, email_service_id: UUID, customer: Customer
) -> tuple[EmailService, EmailDomain, Subdomain]:
    row = (
        await db.execute(
            select(EmailService, EmailDomain, Subdomain)
            .join(EmailDomain, EmailDomain.email_service_id == EmailService.id)
            .join(Subdomain, Subdomain.id == EmailService.subdomain_id)
            .where(
                EmailService.id == email_service_id,
                EmailService.customer_id == customer.id,  # anti-IDOR
                EmailService.deleted_at.is_(None),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio de correo no encontrado.")
    return row[0], row[1], row[2]


def _dns_out(es: EmailService, ed: EmailDomain, site: Subdomain, dns: DnsClient) -> EmailDnsOut:
    state = {
        "MX": ed.mx_verified,
        "SPF": ed.spf_verified,
        "DKIM": ed.dkim_verified,
        "DMARC": ed.dmarc_verified,
    }
    records = [
        EmailDnsRecordOut(
            key=r.key,
            record_type=r.record_type,
            host=r.host,
            name=r.name,
            value=r.value,
            priority=r.priority,
            verified=state[r.key],
        )
        for r in expected_email_records(ed.domain_name, ed, dns.config)
    ]
    return EmailDnsOut(
        email_service_id=es.id,
        domain_name=ed.domain_name,
        managed=site.domain_mode != SiteDomainMode.EXTERNAL_EMAIL,
        records=records,
        all_verified=all_records_verified(ed),
        dns_checked_at=ed.dns_checked_at,
    )


@router.get("/email-services/{email_service_id}/dns", response_model=EmailDnsOut)
async def get_email_dns(
    email_service_id: UUID,
    customer: Customer = Depends(get_current_customer),
    dns: DnsClient = Depends(get_dns_client),
    db: AsyncSession = Depends(get_db),
) -> EmailDnsOut:
    """The mail records of the domain and whether each one is in place."""
    es, ed, site = await _load_owned(db, email_service_id, customer)
    return _dns_out(es, ed, site, dns)


@router.post("/email-services/{email_service_id}/dns/check", response_model=EmailDnsOut)
async def check_my_email_dns(
    email_service_id: UUID,
    customer: Customer = Depends(get_current_customer),
    dns: DnsClient = Depends(get_dns_client),
    resolver: RecordResolver = Depends(get_record_resolver),
    db: AsyncSession = Depends(get_db),
) -> EmailDnsOut:
    """Checks public DNS now for a domain whose DNS the customer keeps."""
    es, ed, site = await _load_owned(db, email_service_id, customer)
    if site.domain_mode != SiteDomainMode.EXTERNAL_EMAIL or not ed.dkim_public_key:
        return _dns_out(es, ed, site, dns)  # we manage these records, or setup has not run yet

    last = ed.dns_checked_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if last is None or utc_now() - last >= MANUAL_CHECK_INTERVAL:
        try:
            await check_email_dns(ed, dns_config=dns.config, resolver=resolver)
        except Exception:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="No se pudo consultar el DNS en este momento. Intenta en unos minutos.",
            ) from None
        await db.commit()
    return _dns_out(es, ed, site, dns)


@router.post(
    "/email-services/{email_service_id}/mailboxes",
    response_model=MailboxOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_mailbox(
    email_service_id: UUID,
    payload: MailboxCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> MailboxOut:
    """Adds a mailbox within the plan's limits."""
    es, ed, _site = await _load_owned(db, email_service_id, customer)
    if es.status != ServiceStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tu correo todavía no está activo. Podrás crear buzones cuando termine la instalación.",
        )

    count, used_quota = (
        await db.execute(
            select(func.count(Mailbox.id), func.coalesce(func.sum(Mailbox.quota_mb), 0)).where(
                Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None)
            )
        )
    ).one()
    if count >= es.max_mailboxes:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Tu plan permite hasta {es.max_mailboxes} buzones. Elimina uno para crear otro.",
        )
    if payload.quota_mb > es.quota_per_mailbox_mb:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Cada buzón puede tener hasta {es.quota_per_mailbox_mb} MB.",
        )
    if int(used_quota) + payload.quota_mb > es.total_quota_mb:
        free = max(es.total_quota_mb - int(used_quota), 0)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Solo te quedan {free} MB libres para repartir entre tus buzones.",
        )

    address = f"{payload.local_part}@{ed.domain_name}"
    taken = (await db.execute(select(Mailbox.id).where(Mailbox.email_address == address))).first()
    alias = (await db.execute(select(EmailAlias.id).where(EmailAlias.source_email == address))).first()
    if taken is not None or alias is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{address} ya existe.")

    quota_bytes = payload.quota_mb * 1024 * 1024
    created = await providers.mailu.create_user(
        email=address,
        password=payload.password,
        quota_bytes=quota_bytes,
        displayed_name=payload.display_name,
    )
    if created.get("status") == "already_exists":
        # Left over in Mailu: take it over with the password just chosen.
        await providers.mailu.update_user(email=address, password=payload.password, quota_bytes=quota_bytes)

    mailbox = Mailbox(
        email_domain_id=ed.id,
        local_part=payload.local_part,
        email_address=address,
        display_name=payload.display_name,
        quota_mb=payload.quota_mb,
        status=ServiceStatus.ACTIVE,
        mailu_synced_at=utc_now(),
    )
    db.add(mailbox)
    await db.flush()
    await record_audit(
        db,
        action="mailbox.created",
        resource_type="mailbox",
        resource_id=mailbox.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        after_state={"email_address": address, "quota_mb": payload.quota_mb},
    )
    await db.commit()
    await db.refresh(mailbox)
    return MailboxOut.model_validate(mailbox)


@router.delete("/mailboxes/{mailbox_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_mailbox(
    mailbox_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Deletes a mailbox and all its mail (cannot be undone)."""
    row = (
        await db.execute(
            select(Mailbox)
            .join(EmailDomain, EmailDomain.id == Mailbox.email_domain_id)
            .join(EmailService, EmailService.id == EmailDomain.email_service_id)
            .where(
                Mailbox.id == mailbox_id,
                Mailbox.deleted_at.is_(None),
                EmailService.customer_id == customer.id,  # anti-IDOR
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buzón no encontrado.")

    address = row.email_address
    await providers.mailu.delete_user(address)
    await record_audit(
        db,
        action="mailbox.deleted",
        resource_type="mailbox",
        resource_id=row.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        before_state={"email_address": address, "quota_mb": row.quota_mb},
    )
    # Removed for good, so the same address can be created again later.
    await db.delete(row)
    await db.commit()


@router.post("/email-services/{email_service_id}/usage", response_model=list[MailboxOut])
async def refresh_my_mailbox_usage(
    email_service_id: UUID,
    customer: Customer = Depends(get_current_customer),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> list[MailboxOut]:
    """Reads from Mailu how much space each mailbox uses."""
    _es, ed, _site = await _load_owned(db, email_service_id, customer)
    mailboxes = (
        await db.execute(
            select(Mailbox)
            .where(Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None))
            .order_by(Mailbox.email_address.asc())
        )
    ).scalars().all()
    for mailbox in mailboxes:
        try:
            info = await providers.mailu.get_user(mailbox.email_address)
        except Exception:
            continue  # keep the last known value
        used = info.get("quota_bytes_used")
        if isinstance(used, (int, float)) and used >= 0:
            mailbox.used_mb = int(used // (1024 * 1024))
    await db.commit()
    return [MailboxOut.model_validate(m) for m in mailboxes]
