from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.crypto import decrypt_secret_payload, encrypt_secret_payload
from app.core.enums import OrderStatus, OrderType, ProvisioningJobStatus, SiteDomainMode
from app.db.base import utc_now
from app.models.operations import ProvisioningJob, ProvisioningJobStep
from app.models.order import Order, WizardConfiguration
from app.models.subdomain import Subdomain
from app.models.user import Customer, User
from app.modules.audit.service import record_audit
from app.modules.provisioning.queue import enqueue_provisioning_job
from app.modules.site_domains.service import site_ready_for_provisioning
from app.modules.wizard.schemas import (
    EmailAliasConfigOut,
    EmailConfigIn,
    EmailConfigOut,
    MailboxConfigOut,
    PlanLimitsOut,
    SocialLinksIn,
    WizardStateOut,
    WordPressConfigIn,
    WordPressConfigOut,
)


def extract_plan_limits(order: Order) -> tuple[str, PlanLimitsOut]:
    if not order.items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El pedido no contiene un plan válido asociado.",
        )
    item = order.items[0]
    snap = item.plan_snapshot or {}
    features = snap.get("features") or []
    feat_int: dict[str, int] = {}
    for f in features:
        key = f.get("key")
        val = f.get("value_int")
        if key and isinstance(val, int):
            feat_int[key] = val

    includes_hosting = bool(snap.get("includes_hosting", item.service_type in {"HOSTING", "BUNDLE"}))
    includes_email = bool(snap.get("includes_email", item.service_type in {"EMAIL", "BUNDLE"}))

    limits = PlanLimitsOut(
        includes_hosting=includes_hosting,
        includes_email=includes_email,
        max_disk_mb=feat_int.get("max_disk_mb", 5120 if includes_hosting else 0),
        max_mailboxes=feat_int.get("max_mailboxes", 5 if includes_email else 0),
        quota_per_mailbox_mb=feat_int.get("quota_per_mailbox_mb", 2048 if includes_email else 0),
        total_mail_quota_mb=feat_int.get("total_mail_quota_mb", 10240 if includes_email else 0),
        max_aliases=feat_int.get("max_aliases", 5 if includes_email else 0),
        hourly_send_limit=feat_int.get("hourly_send_limit", 40 if includes_email else 0),
        daily_send_limit=feat_int.get("daily_send_limit", 200 if includes_email else 0),
    )
    return item.plan_name, limits


async def _load_customer_order(
    db: AsyncSession,
    order_id: UUID,
    customer: Customer,
) -> Order:
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.customer_id == customer.id,
            Order.deleted_at.is_(None),
        )
    )
    order = (await db.execute(stmt)).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pedido no encontrado.")
    return order


def _assert_wizard_accessible(order: Order, *, allow_post_confirm_read: bool = False) -> None:
    if order.order_type != OrderType.PLAN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este pedido no tiene wizard de configuración.",
        )
    allowed = {OrderStatus.PAID, OrderStatus.CONFIGURING}
    if allow_post_confirm_read:
        allowed |= {
            OrderStatus.PROVISIONING,
            OrderStatus.ACTIVE,
            OrderStatus.PROVISIONING_FAILED,
        }
    if order.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "El wizard de configuración solo se habilita después de confirmar el pago "
                f"(estado actual del pedido: {order.status.value})."
            ),
        )


async def _get_or_create_wizard(
    db: AsyncSession,
    order: Order,
    limits: PlanLimitsOut,
) -> WizardConfiguration:
    stmt = select(WizardConfiguration).where(WizardConfiguration.order_id == order.id)
    wizard = (await db.execute(stmt)).scalar_one_or_none()
    if wizard is None:
        initial_step = "WORDPRESS" if limits.includes_hosting else "EMAIL"
        wizard = WizardConfiguration(
            order_id=order.id,
            customer_id=order.customer_id,
            current_step=initial_step,
        )
        db.add(wizard)
        await db.flush()
    if order.status == OrderStatus.PAID:
        order.status = OrderStatus.CONFIGURING
    return wizard


def _build_wizard_state(
    order: Order,
    wizard: WizardConfiguration,
    plan_name: str,
    limits: PlanLimitsOut,
    provisioning_job_id: UUID | None = None,
) -> WizardStateOut:
    secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
    wp_secret_present = bool(secrets_bag.get("wp_admin_password"))
    mb_secrets: dict[str, str] = secrets_bag.get("mailbox_passwords") or {}

    wp_out: WordPressConfigOut | None = None
    if wizard.wp_config:
        wp_raw = dict(wizard.wp_config)
        wp_out = WordPressConfigOut(
            site_title=wp_raw["site_title"],
            business_name=wp_raw["business_name"],
            description=wp_raw.get("description", ""),
            business_category=wp_raw["business_category"],
            template_slug=wp_raw["template_slug"],
            contact_name=wp_raw.get("contact_name"),
            business_address=wp_raw.get("business_address"),
            contact_phone=wp_raw.get("contact_phone"),
            contact_email=wp_raw["contact_email"],
            social_links=SocialLinksIn(**(wp_raw.get("social_links") or {})),
            wp_admin_user=wp_raw["wp_admin_user"],
            has_admin_password=wp_secret_present,
        )

    email_out: EmailConfigOut | None = None
    if wizard.email_config_meta:
        meta = wizard.email_config_meta
        mboxes = [
            MailboxConfigOut(
                local_part=m["local_part"],
                email_address=m["email_address"],
                display_name=m.get("display_name"),
                quota_mb=int(m["quota_mb"]),
                has_password=bool(mb_secrets.get(m["local_part"])),
            )
            for m in (meta.get("mailboxes") or [])
        ]
        aliases = [
            EmailAliasConfigOut(
                source_local_part=a["source_local_part"],
                source_email=a["source_email"],
                destinations=list(a.get("destinations") or []),
            )
            for a in (meta.get("aliases") or [])
        ]
        email_out = EmailConfigOut(
            mailboxes=mboxes,
            aliases=aliases,
            total_allocated_mb=sum(m.quota_mb for m in mboxes),
        )

    site_mode = wizard.site_mode or "WORDPRESS"
    is_wp_ready = (not limits.includes_hosting) or (
        bool(wizard.static_site_meta) if site_mode == "STATIC" else (wp_out is not None and wp_out.has_admin_password)
    )
    is_email_ready = (not limits.includes_email) or (
        email_out is not None
        and len(email_out.mailboxes) >= 1
        and all(m.has_password for m in email_out.mailboxes)
    )
    can_confirm = (
        wizard.confirmed_at is None
        and order.status in {OrderStatus.PAID, OrderStatus.CONFIGURING}
        and is_wp_ready
        and is_email_ready
    )

    return WizardStateOut(
        order_id=order.id,
        order_ref=order.order_ref,
        order_status=order.status,
        subdomain_fqdn=order.subdomain_fqdn,
        plan_name=plan_name,
        plan_limits=limits,
        site_mode=site_mode,
        static_site_ready=bool(wizard.static_site_meta),
        static_site_file_count=(wizard.static_site_meta or {}).get("file_count"),
        current_step=wizard.current_step,
        wp_config=wp_out,
        email_config=email_out,
        is_wordpress_ready=is_wp_ready,
        is_email_ready=is_email_ready,
        can_confirm=can_confirm,
        confirmed_at=wizard.confirmed_at,
        provisioning_job_id=provisioning_job_id,
    )


async def get_wizard_state(
    db: AsyncSession,
    *,
    order_id: UUID,
    customer: Customer,
) -> WizardStateOut:
    order = await _load_customer_order(db, order_id, customer)
    _assert_wizard_accessible(order, allow_post_confirm_read=True)
    plan_name, limits = extract_plan_limits(order)
    wizard = await _get_or_create_wizard(db, order, limits)

    job_stmt = (
        select(ProvisioningJob.id)
        .where(ProvisioningJob.order_id == order.id)
        .order_by(ProvisioningJob.created_at.desc())
        .limit(1)
    )
    job_id = (await db.execute(job_stmt)).scalar_one_or_none()
    await db.commit()
    return _build_wizard_state(order, wizard, plan_name, limits, provisioning_job_id=job_id)


async def save_wordpress_step(
    db: AsyncSession,
    *,
    order_id: UUID,
    payload: WordPressConfigIn,
    customer: Customer,
    actor: User,
    actor_ip: str | None = None,
) -> WizardStateOut:
    order = await _load_customer_order(db, order_id, customer)
    _assert_wizard_accessible(order, allow_post_confirm_read=False)
    plan_name, limits = extract_plan_limits(order)
    if not limits.includes_hosting:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El plan contratado no incluye hosting WordPress.",
        )

    wizard = await _get_or_create_wizard(db, order, limits)
    if wizard.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La configuración ya fue confirmada y no puede modificarse.",
        )

    secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
    if payload.wp_admin_password:
        secrets_bag["wp_admin_password"] = payload.wp_admin_password
    elif not secrets_bag.get("wp_admin_password"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debe definir una contraseña segura para el administrador de WordPress.",
        )

    wizard.wp_config = {
        "site_title": payload.site_title.strip(),
        "business_name": payload.business_name.strip(),
        "description": payload.description.strip(),
        "business_category": payload.business_category,
        "template_slug": payload.template_slug,
        "contact_name": payload.contact_name.strip() if payload.contact_name else None,
        "business_address": payload.business_address.strip() if payload.business_address else None,
        "contact_phone": payload.contact_phone.strip() if payload.contact_phone else None,
        "contact_email": str(payload.contact_email).lower(),
        "social_links": payload.social_links.model_dump(),
        "wp_admin_user": payload.wp_admin_user,
    }
    wizard.site_mode = "WORDPRESS"
    wizard.static_site_meta = None
    wizard.encrypted_secrets = encrypt_secret_payload(secrets_bag)
    wizard.current_step = "EMAIL" if limits.includes_email else "CONFIRM"

    await record_audit(
        db,
        action="wizard.save_wordpress",
        resource_type="wizard_configuration",
        resource_id=wizard.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "order_ref": order.order_ref,
            "template_slug": payload.template_slug,
            "wp_admin_user": payload.wp_admin_user,
        },
    )
    await db.commit()
    return _build_wizard_state(order, wizard, plan_name, limits)


async def save_static_site_step(
    db: AsyncSession,
    *,
    order_id: UUID,
    archive: bytes,
    filename: str,
    customer: Customer,
    actor: User,
    actor_ip: str | None = None,
) -> WizardStateOut:
    """Stage a static site ZIP on VPS 2 after validating the paid order."""
    order = await _load_customer_order(db, order_id, customer)
    _assert_wizard_accessible(order)
    plan_name, limits = extract_plan_limits(order)
    if not limits.includes_hosting:
        raise HTTPException(status_code=400, detail="El plan contratado no incluye hosting web.")
    if len(archive) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="El ZIP no puede superar 25 MB.")
    wizard = await _get_or_create_wizard(db, order, limits)
    if wizard.confirmed_at is not None:
        raise HTTPException(status_code=409, detail="La configuración ya fue confirmada.")
    if not filename.lower().endswith(".zip"):
        raise HTTPException(status_code=422, detail="Sube un archivo ZIP con el sitio estático.")

    from app.integrations.wordpress import WordPressClient

    try:
        staged = await WordPressClient().stage_static_site(
            order_id=str(order.id), filename=filename, archive=archive
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo validar el ZIP: {exc}") from exc

    wizard.site_mode = "STATIC"
    wizard.wp_config = None
    secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
    secrets_bag.pop("wp_admin_password", None)
    wizard.encrypted_secrets = encrypt_secret_payload(secrets_bag) if secrets_bag else None
    wizard.static_site_meta = {
        "order_id": str(order.id),
        "file_count": int(staged["file_count"]),
        "total_size": int(staged["total_size"]),
        "root_index": True,
    }
    wizard.current_step = "EMAIL" if limits.includes_email else "CONFIRM"
    await record_audit(
        db,
        action="wizard.save_static_site",
        resource_type="wizard_configuration",
        resource_id=wizard.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={"order_ref": order.order_ref, **wizard.static_site_meta},
    )
    await db.commit()
    return _build_wizard_state(order, wizard, plan_name, limits)


async def save_email_step(
    db: AsyncSession,
    *,
    order_id: UUID,
    payload: EmailConfigIn,
    customer: Customer,
    actor: User,
    actor_ip: str | None = None,
) -> WizardStateOut:
    order = await _load_customer_order(db, order_id, customer)
    _assert_wizard_accessible(order, allow_post_confirm_read=False)
    plan_name, limits = extract_plan_limits(order)
    if not limits.includes_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El plan contratado no incluye correo empresarial.",
        )

    wizard = await _get_or_create_wizard(db, order, limits)
    if wizard.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La configuración ya fue confirmada y no puede modificarse.",
        )

    # Validate mailbox count against plan_snapshot
    if len(payload.mailboxes) > limits.max_mailboxes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"El plan permite un máximo de {limits.max_mailboxes} buzones "
                f"(enviados: {len(payload.mailboxes)})."
            ),
        )

    # Validate alias count against plan_snapshot
    if len(payload.aliases) > limits.max_aliases:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"El plan permite un máximo de {limits.max_aliases} alias "
                f"(enviados: {len(payload.aliases)})."
            ),
        )

    secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
    existing_mb_passwords: dict[str, str] = dict(secrets_bag.get("mailbox_passwords") or {})
    new_mb_passwords: dict[str, str] = {}

    seen_local_parts: set[str] = set()
    total_quota_mb = 0
    mailboxes_meta: list[dict] = []

    for mb in payload.mailboxes:
        if mb.local_part in seen_local_parts:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Buzón duplicado: {mb.local_part}@{order.subdomain_fqdn}.",
            )
        seen_local_parts.add(mb.local_part)

        if mb.quota_mb > limits.quota_per_mailbox_mb:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"La cuota del buzón {mb.local_part} ({mb.quota_mb} MB) excede el máximo "
                    f"por buzón del plan ({limits.quota_per_mailbox_mb} MB)."
                ),
            )
        total_quota_mb += mb.quota_mb

        if mb.password:
            new_mb_passwords[mb.local_part] = mb.password
        elif mb.local_part in existing_mb_passwords:
            new_mb_passwords[mb.local_part] = existing_mb_passwords[mb.local_part]
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Debe asignar una contraseña segura al buzón {mb.local_part}@{order.subdomain_fqdn}.",
            )

        mailboxes_meta.append(
            {
                "local_part": mb.local_part,
                "email_address": f"{mb.local_part}@{order.subdomain_fqdn}",
                "display_name": mb.display_name.strip() if mb.display_name else None,
                "quota_mb": mb.quota_mb,
            }
        )

    if total_quota_mb > limits.total_mail_quota_mb:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"La cuota total asignada ({total_quota_mb} MB) excede la cuota total del plan "
                f"({limits.total_mail_quota_mb} MB)."
            ),
        )

    seen_aliases: set[str] = set()
    aliases_meta: list[dict] = []
    for al in payload.aliases:
        if al.source_local_part in seen_local_parts:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"El alias '{al.source_local_part}' coincide con un buzón existente.",
            )
        if al.source_local_part in seen_aliases:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Alias duplicado: {al.source_local_part}@{order.subdomain_fqdn}.",
            )
        seen_aliases.add(al.source_local_part)
        aliases_meta.append(
            {
                "source_local_part": al.source_local_part,
                "source_email": f"{al.source_local_part}@{order.subdomain_fqdn}",
                "destinations": [str(d).lower() for d in al.destinations],
            }
        )

    secrets_bag["mailbox_passwords"] = new_mb_passwords
    wizard.email_config_meta = {
        "mailboxes": mailboxes_meta,
        "aliases": aliases_meta,
    }
    wizard.encrypted_secrets = encrypt_secret_payload(secrets_bag)
    wizard.current_step = "CONFIRM"

    await record_audit(
        db,
        action="wizard.save_email",
        resource_type="wizard_configuration",
        resource_id=wizard.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "order_ref": order.order_ref,
            "mailbox_count": len(mailboxes_meta),
            "alias_count": len(aliases_meta),
            "total_quota_mb": total_quota_mb,
        },
    )
    await db.commit()
    return _build_wizard_state(order, wizard, plan_name, limits)


def _build_provisioning_step_names(limits: PlanLimitsOut, wizard: WizardConfiguration) -> list[str]:
    steps = [
        "validate_paid_order",
        "confirm_subdomain_ownership",
        "create_base_dns_records",
    ]
    if limits.includes_hosting:
        steps.append("create_cyberpanel_site")
        if wizard.site_mode == "STATIC":
            steps.append("publish_static_site")
        else:
            steps.extend(["create_mariadb_database", "install_wordpress_wpcli", "configure_wordpress_site"])
    if limits.includes_email:
        steps.extend(
            [
                "create_mailu_domain",
                "create_mailu_mailboxes_and_aliases",
                "publish_dkim_and_email_dns",
            ]
        )
    steps.append("verify_dns_records")
    if limits.includes_hosting:
        steps.append("issue_ssl_certificate")
    if limits.includes_hosting:
        steps.append("verify_web_access")
    if limits.includes_email:
        steps.append("verify_email_service")
    steps.append("finalize_and_notify_customer")
    return steps


async def confirm_wizard_and_queue_provisioning(
    db: AsyncSession,
    *,
    order_id: UUID,
    confirm_installation: bool,
    customer: Customer,
    actor: User,
    actor_ip: str | None = None,
) -> WizardStateOut:
    if not confirm_installation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debe confirmar explícitamente el resumen antes de iniciar la instalación.",
        )

    order = await _load_customer_order(db, order_id, customer)
    _assert_wizard_accessible(order, allow_post_confirm_read=False)
    plan_name, limits = extract_plan_limits(order)
    wizard = await _get_or_create_wizard(db, order, limits)

    if wizard.confirmed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Esta configuración ya fue confirmada anteriormente.",
        )

    preview = _build_wizard_state(order, wizard, plan_name, limits)
    if not preview.is_wordpress_ready:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Falta completar la configuración del sitio web antes de confirmar.",
        )
    if not preview.is_email_ready:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Falta completar la configuración de buzones de correo antes de confirmar.",
        )

    now = utc_now()
    wizard.confirmed_at = now
    wizard.current_step = "CONFIRMED"
    order.status = OrderStatus.PROVISIONING

    # Create idempotent provisioning job + ordered steps (executed by Celery in Phase 4)
    idem_key = f"provision-initial-{order.id}"
    existing_job = (
        await db.execute(select(ProvisioningJob).where(ProvisioningJob.idempotency_key == idem_key))
    ).scalar_one_or_none()

    if existing_job is None:
        job = ProvisioningJob(
            order_id=order.id,
            customer_id=customer.id,
            job_type="INITIAL_PROVISION",
            status=ProvisioningJobStatus.QUEUED,
            idempotency_key=idem_key,
        )
        db.add(job)
        await db.flush()

        for idx, step_name in enumerate(_build_provisioning_step_names(limits, wizard), start=1):
            db.add(
                ProvisioningJobStep(
                    job_id=job.id,
                    step_order=idx,
                    step_name=step_name,
                    status=ProvisioningJobStatus.QUEUED,
                )
            )
    else:
        job = existing_job

    await record_audit(
        db,
        action="wizard.confirm_and_queue_provisioning",
        resource_type="order",
        resource_id=order.id,
        actor=actor,
        actor_ip=actor_ip,
        after_state={
            "order_ref": order.order_ref,
            "order_status": order.status.value,
            "provisioning_job_id": str(job.id),
        },
    )
    await db.commit()

    # A full domain that does not point at our nameservers yet keeps the job QUEUED;
    # the delegation check (workers.tasks.site_domains) dispatches it later.
    site = (
        (await db.execute(select(Subdomain).where(Subdomain.id == order.subdomain_id))).scalar_one_or_none()
        if order.subdomain_id
        else None
    )
    waiting_for_dns = order.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN and not site_ready_for_provisioning(site)

    # Publish only after commit so the worker can always see the job.
    if settings.CELERY_AUTO_DISPATCH and job.status == ProvisioningJobStatus.QUEUED and not waiting_for_dns:
        task_id = await enqueue_provisioning_job(job.id)
        if task_id:
            job.celery_task_id = task_id
            await db.commit()

    return _build_wizard_state(order, wizard, plan_name, limits, provisioning_job_id=job.id)
