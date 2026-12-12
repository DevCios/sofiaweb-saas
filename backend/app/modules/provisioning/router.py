from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_client_ip,
    get_current_customer,
    get_current_user,
    require_roles,
)
from app.core.enums import SiteDomainMode, UserRole
from app.db.session import get_db
from app.models.operations import ProvisioningJob, ProvisioningJobStep
from app.models.order import Order, Subscription
from app.models.plan import Plan
from app.models.service import EmailAlias, EmailDomain, EmailService, HostingService, Mailbox
from app.models.subdomain import Subdomain
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.provisioning.orchestrator import execute_provisioning_job
from app.modules.provisioning.providers import ProvisioningProviders, get_provisioning_providers
from app.modules.provisioning.schemas import (
    CustomerServicesOverviewOut,
    EmailAliasOut,
    EmailServiceOut,
    HostingServiceOut,
    MailboxOut,
    MailboxPasswordChangeRequest,
    ProvisioningJobOut,
    ProvisioningJobStepOut,
    SubscriptionSummaryOut,
)

router = APIRouter(tags=["Aprovisionamiento y Servicios"])


async def _serialize_job(db: AsyncSession, job: ProvisioningJob) -> ProvisioningJobOut:
    steps = (
        await db.execute(
            select(ProvisioningJobStep)
            .where(ProvisioningJobStep.job_id == job.id)
            .order_by(ProvisioningJobStep.step_order.asc())
        )
    ).scalars().all()
    return ProvisioningJobOut(
        id=job.id,
        order_id=job.order_id,
        customer_id=job.customer_id,
        job_type=job.job_type,
        status=job.status,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error_summary=job.error_summary,
        steps=[ProvisioningJobStepOut.model_validate(s) for s in steps],
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("/services/me", response_model=CustomerServicesOverviewOut)
async def get_my_services(
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> CustomerServicesOverviewOut:
    # Hosting services
    hs_rows = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(HostingService.customer_id == customer.id, HostingService.deleted_at.is_(None))
            .order_by(HostingService.created_at.desc())
        )
    ).all()
    hosting_out = [
        HostingServiceOut(
            id=hs.id,
            subdomain_id=hs.subdomain_id,
            subdomain_fqdn=fqdn,
            status=hs.status,
            site_mode=hs.site_mode,
            wp_admin_user=hs.wp_admin_user,
            wp_site_title=hs.wp_site_title,
            wp_theme=hs.wp_theme,
            ssl_status=hs.ssl_status,
            disk_quota_mb=hs.disk_quota_mb,
            disk_used_mb=hs.disk_used_mb,
            created_at=hs.created_at,
        )
        for hs, fqdn in hs_rows
    ]

    # Email services + domain + mailboxes + aliases
    es_rows = (
        await db.execute(
            select(EmailService, EmailDomain, Subdomain.domain_mode)
            .join(EmailDomain, EmailDomain.email_service_id == EmailService.id)
            .join(Subdomain, Subdomain.id == EmailService.subdomain_id)
            .where(EmailService.customer_id == customer.id, EmailService.deleted_at.is_(None))
            .order_by(EmailService.created_at.desc())
        )
    ).all()
    email_out: list[EmailServiceOut] = []
    for es, ed, site_mode in es_rows:
        mbs = (
            await db.execute(
                select(Mailbox)
                .where(Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None))
                .order_by(Mailbox.email_address.asc())
            )
        ).scalars().all()
        aliases = (
            await db.execute(
                select(EmailAlias)
                .where(EmailAlias.email_domain_id == ed.id)
                .order_by(EmailAlias.source_email.asc())
            )
        ).scalars().all()
        email_out.append(
            EmailServiceOut(
                id=es.id,
                subdomain_id=es.subdomain_id,
                domain_name=ed.domain_name,
                status=es.status,
                max_mailboxes=es.max_mailboxes,
                quota_per_mailbox_mb=es.quota_per_mailbox_mb,
                total_quota_mb=es.total_quota_mb,
                hourly_send_limit=es.hourly_send_limit,
                daily_send_limit=es.daily_send_limit,
                reputation_status=es.reputation_status,
                spf_verified=ed.spf_verified,
                dkim_verified=ed.dkim_verified,
                dmarc_verified=ed.dmarc_verified,
                mx_verified=ed.mx_verified,
                dns_managed=site_mode != SiteDomainMode.EXTERNAL_EMAIL,
                max_aliases=es.max_aliases,
                mailboxes=[MailboxOut.model_validate(m) for m in mbs],
                aliases=[EmailAliasOut.model_validate(a) for a in aliases],
                created_at=es.created_at,
            )
        )

    # Provisioning jobs
    jobs = (
        await db.execute(
            select(ProvisioningJob)
            .where(ProvisioningJob.customer_id == customer.id)
            .order_by(ProvisioningJob.created_at.desc())
        )
    ).scalars().all()
    jobs_out = [await _serialize_job(db, j) for j in jobs]

    # Subscriptions
    sub_rows = (
        await db.execute(
            select(Subscription, Plan, Subdomain.fqdn)
            .join(Plan, Plan.id == Subscription.plan_id)
            .join(Subdomain, Subdomain.id == Subscription.subdomain_id)
            .where(Subscription.customer_id == customer.id, Subscription.deleted_at.is_(None))
            .order_by(Subscription.created_at.desc())
        )
    ).all()
    subs_out = [
        SubscriptionSummaryOut(
            id=sub.id,
            order_id=sub.order_id,
            plan_code=plan.code,
            plan_name=plan.name,
            billing_cycle=plan.billing_cycle,
            price_pen=f"{plan.price_pen:.2f}",
            subdomain_fqdn=fqdn,
            status=sub.status,
            current_period_start=sub.current_period_start,
            current_period_end=sub.current_period_end,
            auto_renew=sub.auto_renew,
            created_at=sub.created_at,
        )
        for sub, plan, fqdn in sub_rows
    ]

    return CustomerServicesOverviewOut(
        hosting_services=hosting_out,
        email_services=email_out,
        provisioning_jobs=jobs_out,
        subscriptions=subs_out,
    )


@router.get("/orders/{order_id}/provisioning", response_model=ProvisioningJobOut)
async def get_order_provisioning_status(
    order_id: UUID,
    customer: Customer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db),
) -> ProvisioningJobOut:
    # Anti-IDOR: strictly scoped by customer_id
    order = (
        await db.execute(
            select(Order).where(
                Order.id == order_id,
                Order.customer_id == customer.id,
                Order.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")

    job = (
        await db.execute(
            select(ProvisioningJob)
            .where(ProvisioningJob.order_id == order.id)
            .order_by(ProvisioningJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Aún no existe un trabajo de aprovisionamiento para este pedido.",
        )
    return await _serialize_job(db, job)


@router.post("/mailboxes/{mailbox_id}/password")
async def change_my_mailbox_password(
    mailbox_id: UUID,
    payload: MailboxPasswordChangeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    customer: Customer = Depends(get_current_customer),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Tenant-isolated mailbox password update via Mailu REST API (global token stays in backend)."""
    stmt = (
        select(Mailbox, EmailService)
        .join(EmailDomain, EmailDomain.id == Mailbox.email_domain_id)
        .join(EmailService, EmailService.id == EmailDomain.email_service_id)
        .where(
            Mailbox.id == mailbox_id,
            Mailbox.deleted_at.is_(None),
            EmailService.customer_id == customer.id,
        )
    )
    row = (await db.execute(stmt)).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Buzón no encontrado.")

    mailbox, _email_service = row
    await providers.mailu.update_user(
        email=mailbox.email_address,
        password=payload.new_password,
    )
    await record_audit(
        db,
        action="mailbox.password_changed",
        resource_type="mailbox",
        resource_id=mailbox.id,
        actor=current_user,
        actor_ip=get_client_ip(request),
        after_state={"email_address": mailbox.email_address},
    )
    await db.commit()
    return {"status": "updated", "email_address": mailbox.email_address}


@router.get("/admin/provisioning-jobs", response_model=list[ProvisioningJobOut])
async def admin_list_provisioning_jobs(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[ProvisioningJobOut]:
    jobs = (
        await db.execute(select(ProvisioningJob).order_by(ProvisioningJob.created_at.desc()))
    ).scalars().all()
    return [await _serialize_job(db, j) for j in jobs]


@router.post("/admin/provisioning-jobs/{job_id}/run", response_model=ProvisioningJobOut)
async def admin_run_or_retry_provisioning_job(
    job_id: UUID,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> ProvisioningJobOut:
    existing = (
        await db.execute(select(ProvisioningJob).where(ProvisioningJob.id == job_id))
    ).scalar_one_or_none()
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Trabajo de aprovisionamiento no encontrado.",
        )

    job = await execute_provisioning_job(
        db,
        job_id=job_id,
        providers=providers,
        actor=admin,
        actor_ip=get_client_ip(request),
    )
    return await _serialize_job(db, job)
