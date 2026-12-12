import asyncio
from datetime import timedelta
import re
import secrets
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.crypto import decrypt_secret_payload, encrypt_secret_payload
from app.core.mailer import send_provisioning_completed_email
from app.core.enums import (
    DnsRecordType,
    OrderStatus,
    ProvisioningJobStatus,
    ServiceStatus,
    SiteDomainMode,
    SubdomainStatus,
    SubscriptionStatus,
)
from app.db.base import utc_now
from app.integrations.pay_sofia import PaySofiaOrderStatus
from app.integrations.powerdns import canonical_fqdn
from app.models.operations import ProvisioningJob, ProvisioningJobStep
from app.models.order import Order, Payment, Subscription, WizardConfiguration
from app.models.service import (
    DnsRecord,
    DnsZone,
    EmailAlias,
    EmailDomain,
    EmailService,
    HostingService,
    Mailbox,
    Server,
)
from app.models.subdomain import Subdomain
from app.models.user import User
from app.modules.audit.service import record_audit
from app.modules.provisioning.providers import ProvisioningProviders
from app.modules.site_domains.service import ensure_site_zone, site_ready_for_provisioning
from app.modules.wizard.service import extract_plan_limits
from app.modules.wordpress_releases.service import (
    get_active_base_plugin_slugs,
    get_active_core_version,
)


def _safe_identifier(prefix: str, label: str, max_len: int = 16) -> str:
    clean = re.sub(r"[^a-z0-9]", "", label.lower())
    base = f"{prefix}{clean}"[: max_len - 4]
    return f"{base}{secrets.token_hex(2)}"[:max_len]


def _normalize_mailu_dkim_txt(raw_dkim: str) -> str:
    """Extrae un valor TXT DKIM limpio (`v=DKIM1; k=rsa; p=...`) desde cualquier formato de Mailu.

    Mailu 2024.06+ devuelve `dns_dkim` como línea completa de zona DNS:
      dkim._domainkey.ejemplo.gon.pe. 600 IN TXT "v=DKIM1; k=rsa; p=MIIBIjAN..."
    Versiones anteriores devolvían `dkim_publickey` con solo la clave base64.
    """
    value = str(raw_dkim).strip()
    # Si viene como línea de zona DNS (ej. `... IN TXT "..."`), extrae y concatena los bloques entre comillas
    if "IN TXT" in value.upper():
        quoted_parts = re.findall(r'"([^"]*)"', value)
        if quoted_parts:
            value = "".join(quoted_parts).strip()
        else:
            value = re.split(r"\bIN\s+TXT\b", value, maxsplit=1, flags=re.IGNORECASE)[-1].strip()
    # Quita comillas externas si existieran
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        value = value[1:-1].strip()
    if not value.startswith("v=DKIM1"):
        return f"v=DKIM1; k=rsa; p={value}"
    return value


async def _upsert_dns_record_row(
    db: AsyncSession,
    *,
    zone_id: UUID,
    subdomain_id: UUID,
    name: str,
    record_type: DnsRecordType,
    content: str,
    ttl: int = 300,
    managed_by: str = "PROVISIONING",
) -> DnsRecord:
    cname = canonical_fqdn(name)
    stmt = select(DnsRecord).where(
        DnsRecord.zone_id == zone_id,
        DnsRecord.name == cname,
        DnsRecord.record_type == record_type,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        row = DnsRecord(
            zone_id=zone_id,
            subdomain_id=subdomain_id,
            name=cname,
            record_type=record_type,
            ttl=ttl,
            content=content,
            managed_by_service=managed_by,
            sync_status="SYNCED",
        )
        db.add(row)
    else:
        row.ttl = ttl
        row.content = content
        row.sync_status = "SYNCED"
    return row


async def execute_provisioning_job(
    db: AsyncSession,
    *,
    job_id: UUID,
    providers: ProvisioningProviders,
    actor: User | None = None,
    actor_ip: str | None = None,
) -> ProvisioningJob:
    """Idempotent, resumable saga orchestrator for VPS 2 service provisioning.

    - Skips any step already marked COMPLETED.
    - Never marks a service ACTIVE until all verification steps pass.
    - Purges temporary wizard credentials upon successful completion.
    """
    job = (
        await db.execute(
            select(ProvisioningJob).where(ProvisioningJob.id == job_id).with_for_update()
        )
    ).scalar_one_or_none()
    if not job:
        raise ValueError(f"ProvisioningJob {job_id} no existe.")

    if job.status == ProvisioningJobStatus.COMPLETED:
        return job

    now = utc_now()
    if (
        job.status == ProvisioningJobStatus.RUNNING
        and job.started_at is not None
        and now - job.started_at < timedelta(minutes=30)
    ):
        # A queue delivery and an admin click can arrive together. The row lock serializes
        # them; after the first commits RUNNING, the second observes it and must not replay.
        return job

    steps = (
        await db.execute(
            select(ProvisioningJobStep)
            .where(ProvisioningJobStep.job_id == job.id)
            .order_by(ProvisioningJobStep.step_order.asc())
        )
    ).scalars().all()

    order = (
        await db.execute(
            select(Order)
            .options(selectinload(Order.items), selectinload(Order.customer))
            .where(Order.id == job.order_id)
        )
    ).scalar_one()

    wizard = (
        await db.execute(
            select(WizardConfiguration).where(WizardConfiguration.order_id == order.id)
        )
    ).scalar_one_or_none()

    _plan_name, limits = extract_plan_limits(order)

    job.status = ProvisioningJobStatus.RUNNING
    job.attempts += 1
    job.started_at = now
    job.finished_at = None
    job.error_summary = None
    if order.status == OrderStatus.PROVISIONING_FAILED:
        order.status = OrderStatus.PROVISIONING
    await db.commit()

    # Shared runtime references loaded lazily/idempotently as steps execute
    ctx: dict[str, Any] = {}

    async def get_subdomain() -> Subdomain:
        if "subdomain" not in ctx:
            if order.subdomain_id is not None:
                stmt = select(Subdomain).where(Subdomain.id == order.subdomain_id)
            elif order.domain_mode == SiteDomainMode.GONPE_SUBDOMAIN:
                stmt = select(Subdomain).where(Subdomain.label == order.subdomain_fqdn.split(".")[0])
            else:
                stmt = select(Subdomain).where(Subdomain.fqdn == order.subdomain_fqdn)
            sub = (await db.execute(stmt)).scalar_one_or_none()
            if not sub:
                raise RuntimeError(f"Subdominio {order.subdomain_fqdn} no encontrado en BD.")
            ctx["subdomain"] = sub
        return ctx["subdomain"]

    async def get_subscription() -> Subscription:
        if "subscription" not in ctx:
            sub = (
                await db.execute(select(Subscription).where(Subscription.order_id == order.id))
            ).scalar_one_or_none()
            if not sub:
                sd = await get_subdomain()
                sub = Subscription(
                    customer_id=order.customer_id,
                    plan_id=order.items[0].plan_id,
                    order_id=order.id,
                    subdomain_id=sd.id,
                    status=SubscriptionStatus.PENDING,
                )
                db.add(sub)
                await db.flush()
            ctx["subscription"] = sub
        return ctx["subscription"]

    async def get_zone() -> DnsZone:
        if "zone" not in ctx:
            sd = await get_subdomain()
            if sd.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
                # A full domain has its own zone (created when delegation is checked).
                ctx["zone"] = await ensure_site_zone(db, providers.powerdns, sd)
                return ctx["zone"]
            zname = providers.powerdns.config.canonical_zone
            zone = (
                await db.execute(select(DnsZone).where(DnsZone.zone_name == zname))
            ).scalar_one_or_none()
            if not zone:
                zone = DnsZone(zone_name=zname, serial=1)
                db.add(zone)
                await db.flush()
            ctx["zone"] = zone
        return ctx["zone"]

    async def get_vps2_server() -> Server | None:
        if "server" not in ctx:
            ctx["server"] = (
                await db.execute(select(Server).where(Server.code == "VPS2_HOSTING"))
            ).scalar_one_or_none()
        return ctx["server"]

    async def get_hosting_service() -> HostingService:
        sd = await get_subdomain()
        hs = (
            await db.execute(select(HostingService).where(HostingService.subdomain_id == sd.id))
        ).scalar_one_or_none()
        if not hs:
            raise RuntimeError("HostingService no inicializado.")
        return hs

    async def get_email_service_and_domain() -> tuple[EmailService, EmailDomain]:
        sd = await get_subdomain()
        es = (
            await db.execute(select(EmailService).where(EmailService.subdomain_id == sd.id))
        ).scalar_one_or_none()
        if not es:
            raise RuntimeError("EmailService no inicializado.")
        ed = (
            await db.execute(select(EmailDomain).where(EmailDomain.email_service_id == es.id))
        ).scalar_one_or_none()
        if not ed:
            raise RuntimeError("EmailDomain no inicializado.")
        return es, ed

    async def run_step(step_name: str) -> dict[str, Any]:
        fqdn = order.subdomain_fqdn
        label = fqdn.split(".")[0]

        if step_name == "validate_paid_order":
            approved_pay = (
                await db.execute(
                    select(Payment).where(
                        Payment.order_id == order.id,
                        Payment.provider_status == PaySofiaOrderStatus.APPROVED.value,
                    )
                )
            ).scalar_one_or_none()
            if not approved_pay:
                raise RuntimeError(
                    "Bloqueado: el pedido no cuenta con un pago 'approved' verificado en PAY SOFIA."
                )
            if not wizard or wizard.confirmed_at is None:
                raise RuntimeError("Bloqueado: el wizard del cliente no ha sido confirmado.")
            sd = await get_subdomain()
            if not site_ready_for_provisioning(sd):
                ns = ", ".join(n.rstrip(".") for n in providers.powerdns.config.platform_nameservers)
                raise RuntimeError(
                    f"Bloqueado: el dominio {sd.fqdn} aún no apunta a los servidores DNS de la plataforma ({ns})."
                )
            return {"payment_id": str(approved_pay.id), "wizard_id": str(wizard.id)}

        if step_name == "confirm_subdomain_ownership":
            sd = await get_subdomain()
            if sd.customer_id != order.customer_id:
                raise RuntimeError("El subdominio no pertenece al cliente del pedido.")
            order.subdomain_id = sd.id
            await get_subscription()
            return {"subdomain_id": str(sd.id), "fqdn": sd.fqdn}

        if step_name == "create_base_dns_records":
            sd = await get_subdomain()
            if sd.domain_mode == SiteDomainMode.EXTERNAL_EMAIL:
                # The customer keeps their DNS and adds our mail records themselves.
                return {"records": [], "dns": "customer"}
            zone = await get_zone()
            created: list[str] = []
            vps2_ip = providers.powerdns.config.VPS2_PUBLIC_IPV4
            records: list[dict[str, Any]] = []
            db_records: list[tuple[str, DnsRecordType, str]] = []
            if limits.includes_hosting:
                web_names = [fqdn]
                if sd.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
                    web_names.append(f"www.{fqdn}")  # full domains are also reached as www.
                for web_name in web_names:
                    records.append({"name": web_name, "record_type": "A", "content": vps2_ip, "ttl": 300})
                    db_records.append((web_name, DnsRecordType.A, vps2_ip))
                    created.append(f"A {web_name} -> {vps2_ip}")

            if limits.includes_email:
                mail_host = canonical_fqdn(providers.powerdns.config.MAIL_PRIMARY_HOSTNAME)
                mx_content = f"10 {mail_host}"
                records.append({"name": fqdn, "record_type": "MX", "content": mx_content, "ttl": 300})
                db_records.append((fqdn, DnsRecordType.MX, mx_content))
                spf_val = f"v=spf1 mx ip4:{vps2_ip} -all"
                records.append({"name": fqdn, "record_type": "TXT", "content": spf_val, "ttl": 300})
                db_records.append((fqdn, DnsRecordType.TXT, spf_val))
                dmarc_name = f"_dmarc.{fqdn}"
                dmarc_val = (
                    f"v=DMARC1; p=quarantine; rua=mailto:{providers.powerdns.config.DMARC_RUA_EMAIL}; "
                    "adkim=r; aspf=r"
                )
                records.append({"name": dmarc_name, "record_type": "TXT", "content": dmarc_val, "ttl": 300})
                db_records.append((dmarc_name, DnsRecordType.TXT, dmarc_val))
                created.extend([f"MX {fqdn}", f"TXT(SPF) {fqdn}", f"TXT(DMARC) {dmarc_name}"])
            if records:
                saved_records = await providers.powerdns.upsert_records(records, zone=zone.zone_name)
                for (name, record_type, _), saved in zip(db_records, saved_records, strict=True):
                    await _upsert_dns_record_row(
                        db,
                        zone_id=zone.id,
                        subdomain_id=sd.id,
                        name=name,
                        record_type=record_type,
                        content=saved["content"],
                    )
            return {"records": created}

        if step_name == "create_cyberpanel_site":
            sd = await get_subdomain()
            sub = await get_subscription()
            srv = await get_vps2_server()
            hs = (
                await db.execute(select(HostingService).where(HostingService.subdomain_id == sd.id))
            ).scalar_one_or_none()
            if hs is None:
                cp_user = _safe_identifier("gp_", label, max_len=14)
                hs = HostingService(
                    customer_id=order.customer_id,
                    subscription_id=sub.id,
                    subdomain_id=sd.id,
                    server_id=srv.id if srv else None,
                    status=ServiceStatus.PROVISIONING,
                    site_mode=wizard.site_mode if wizard else "WORDPRESS",
                    wp_shared_core=(wizard.site_mode != "STATIC") if wizard else True,
                    cyberpanel_user=cp_user,
                    cyberpanel_package=providers.cyberpanel.config.CYBERPANEL_DEFAULT_PACKAGE,
                    wp_admin_user=(wizard.wp_config or {}).get("wp_admin_user") if wizard else None,
                    wp_site_title=(wizard.wp_config or {}).get("site_title") if wizard else None,
                    wp_theme=(wizard.wp_config or {}).get("template_slug") if wizard else None,
                    disk_quota_mb=limits.max_disk_mb,
                )
                db.add(hs)
                await db.flush()

            owner_email = (wizard.wp_config or {}).get("contact_email") or f"owner@{fqdn}"
            await providers.cyberpanel.create_website(
                domain_name=fqdn,
                owner_email=owner_email,
                website_owner=hs.cyberpanel_user or _safe_identifier("gp_", label, 14),
                owner_password=secrets.token_urlsafe(18),
                package_name=hs.cyberpanel_package,
            )
            if hs.site_mode != "STATIC":
                await providers.cyberpanel.set_php_version(domain_name=fqdn)
            return {"cyberpanel_user": hs.cyberpanel_user, "domain": fqdn}

        if step_name == "create_mariadb_database":
            hs = await get_hosting_service()
            secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets if wizard else None)
            if not hs.db_name:
                hs.db_name = _safe_identifier("db_", label, max_len=16)
            if not hs.db_user:
                hs.db_user = _safe_identifier("du_", label, max_len=16)
            db_pass = secrets_bag.get("wp_db_password") or secrets.token_urlsafe(20)
            secrets_bag["wp_db_password"] = db_pass
            if wizard:
                wizard.encrypted_secrets = encrypt_secret_payload(secrets_bag)

            await providers.cyberpanel.create_database(
                domain_name=fqdn,
                db_name=hs.db_name,
                db_user=hs.db_user,
                db_password=db_pass,
            )
            return {"db_name": hs.db_name, "db_user": hs.db_user}

        if step_name == "install_wordpress_wpcli":
            hs = await get_hosting_service()
            if not wizard or not wizard.wp_config:
                raise RuntimeError("Falta configuración de WordPress.")
            secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
            wp_pass = secrets_bag.get("wp_admin_password")
            db_pass = secrets_bag.get("wp_db_password")
            if not wp_pass or not db_pass:
                raise RuntimeError("Faltan credenciales cifradas para instalar WordPress.")

            base_plugins = await get_active_base_plugin_slugs(db, hs.wp_release_channel)
            active_core = await get_active_core_version(db, hs.wp_release_channel)
            res = await providers.wordpress.install_wordpress(
                domain_name=fqdn,
                system_user=hs.cyberpanel_user or "gonpeuser",
                db_name=hs.db_name or "",
                db_user=hs.db_user or "",
                db_password=db_pass,
                site_title=wizard.wp_config["site_title"],
                admin_user=wizard.wp_config["wp_admin_user"],
                admin_password=wp_pass,
                admin_email=wizard.wp_config["contact_email"],
                use_shared_core=hs.wp_shared_core,
                release_channel=hs.wp_release_channel,
                base_plugins=base_plugins,
            )
            if active_core:
                hs.wp_core_version = active_core
            return {"installed": True, "wp_result": res}

        if step_name == "configure_wordpress_site":
            hs = await get_hosting_service()
            if not wizard or not wizard.wp_config:
                raise RuntimeError("Falta configuración de WordPress.")
            secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
            mb_passwords: dict[str, str] = secrets_bag.get("mailbox_passwords") or {}

            smtp_user: str | None = None
            smtp_password: str | None = None
            if limits.includes_email and wizard.email_config_meta:
                first_mb = (wizard.email_config_meta.get("mailboxes") or [None])[0]
                if first_mb:
                    smtp_user = first_mb["email_address"]
                    smtp_password = mb_passwords.get(first_mb["local_part"])

            res = await providers.wordpress.configure_wordpress(
                domain_name=fqdn,
                system_user=hs.cyberpanel_user or "gonpeuser",
                template_slug=wizard.wp_config["template_slug"],
                business_name=wizard.wp_config["business_name"],
                description=wizard.wp_config.get("description", ""),
                smtp_user=smtp_user,
                smtp_password=smtp_password,
            )
            return {"configured": True, "theme": wizard.wp_config["template_slug"], "wp_result": res}

        if step_name == "publish_static_site":
            hs = await get_hosting_service()
            if not wizard or not wizard.static_site_meta or wizard.static_site_meta.get("order_id") != str(order.id):
                raise RuntimeError("No hay un paquete estático validado para este pedido.")
            res = await providers.wordpress.publish_static_site(
                order_id=str(order.id),
                domain_name=fqdn,
                system_user=hs.cyberpanel_user or "",
            )
            return {"published": True, "domain": fqdn, **res}

        if step_name == "create_mailu_domain":
            sd = await get_subdomain()
            sub = await get_subscription()
            srv = await get_vps2_server()
            es = (
                await db.execute(select(EmailService).where(EmailService.subdomain_id == sd.id))
            ).scalar_one_or_none()
            if es is None:
                es = EmailService(
                    customer_id=order.customer_id,
                    subscription_id=sub.id,
                    subdomain_id=sd.id,
                    server_id=srv.id if srv else None,
                    status=ServiceStatus.PROVISIONING,
                    max_mailboxes=limits.max_mailboxes,
                    quota_per_mailbox_mb=limits.quota_per_mailbox_mb,
                    total_quota_mb=limits.total_mail_quota_mb,
                    max_aliases=limits.max_aliases,
                    hourly_send_limit=limits.hourly_send_limit,
                    daily_send_limit=limits.daily_send_limit,
                )
                db.add(es)
                await db.flush()

            ed = (
                await db.execute(select(EmailDomain).where(EmailDomain.email_service_id == es.id))
            ).scalar_one_or_none()
            if ed is None:
                ed = EmailDomain(
                    email_service_id=es.id,
                    domain_name=fqdn,
                    dkim_selector=providers.mailu.config.MAILU_DKIM_SELECTOR,
                )
                db.add(ed)
                await db.flush()

            await providers.mailu.create_domain(
                domain_name=fqdn,
                max_users=limits.max_mailboxes,
                max_aliases=limits.max_aliases,
                max_quota_bytes=limits.total_mail_quota_mb * 1024 * 1024,
            )
            ed.mailu_synced = True
            return {"domain_name": fqdn, "max_users": limits.max_mailboxes}

        if step_name == "create_mailu_mailboxes_and_aliases":
            _es, ed = await get_email_service_and_domain()
            if not wizard or not wizard.email_config_meta:
                raise RuntimeError("Falta configuración de buzones en el wizard.")
            secrets_bag = decrypt_secret_payload(wizard.encrypted_secrets)
            mb_passwords: dict[str, str] = secrets_bag.get("mailbox_passwords") or {}

            mailboxes = wizard.email_config_meta.get("mailboxes") or []
            for mailbox in mailboxes:
                if not mb_passwords.get(mailbox["local_part"]):
                    raise RuntimeError(f"Falta contraseña cifrada para {mailbox['email_address']}.")
            await asyncio.gather(*(
                providers.mailu.create_user(
                    email=mailbox["email_address"],
                    password=mb_passwords[mailbox["local_part"]],
                    quota_bytes=int(mailbox["quota_mb"]) * 1024 * 1024,
                    displayed_name=mailbox.get("display_name"),
                )
                for mailbox in mailboxes
            ))

            created_mbs: list[str] = []
            for m in mailboxes:
                mb_row = (
                    await db.execute(
                        select(Mailbox).where(Mailbox.email_address == m["email_address"])
                    )
                ).scalar_one_or_none()
                if mb_row is None:
                    mb_row = Mailbox(
                        email_domain_id=ed.id,
                        local_part=m["local_part"],
                        email_address=m["email_address"],
                        display_name=m.get("display_name"),
                        quota_mb=int(m["quota_mb"]),
                        status=ServiceStatus.PROVISIONING,
                        mailu_synced_at=utc_now(),
                    )
                    db.add(mb_row)
                else:
                    mb_row.mailu_synced_at = utc_now()
                created_mbs.append(m["email_address"])

            aliases = wizard.email_config_meta.get("aliases") or []
            await asyncio.gather(*(
                providers.mailu.create_alias(
                    source_email=alias["source_email"],
                    destinations=alias["destinations"],
                )
                for alias in aliases
            ))
            created_aliases: list[str] = []
            for a in aliases:
                al_row = (
                    await db.execute(
                        select(EmailAlias).where(EmailAlias.source_email == a["source_email"])
                    )
                ).scalar_one_or_none()
                if al_row is None:
                    db.add(
                        EmailAlias(
                            email_domain_id=ed.id,
                            source_email=a["source_email"],
                            destination_emails=a["destinations"],
                            is_active=True,
                        )
                    )
                created_aliases.append(a["source_email"])

            return {"mailboxes": created_mbs, "aliases": created_aliases}

        if step_name == "publish_dkim_and_email_dns":
            sd = await get_subdomain()
            _es, ed = await get_email_service_and_domain()
            await providers.mailu.generate_dkim(fqdn)
            dom_info = await providers.mailu.get_domain(fqdn)
            dkim_record = dom_info.get("dkim_publickey") or dom_info.get("dns_dkim")
            if not dkim_record:
                raise RuntimeError(f"Mailu no devolvió clave pública DKIM para {fqdn}.")
            dkim_txt = _normalize_mailu_dkim_txt(str(dkim_record))

            dkim_name = f"{ed.dkim_selector}._domainkey.{fqdn}"
            if sd.domain_mode == SiteDomainMode.EXTERNAL_EMAIL:
                # Shown to the customer to copy into their own DNS.
                ed.dkim_public_key = dkim_txt
                return {"dkim_record_name": dkim_name, "dns": "customer"}
            zone = await get_zone()
            rec = await providers.powerdns.upsert_record(
                name=dkim_name, record_type="TXT", content=dkim_txt, ttl=300, zone=zone.zone_name
            )
            await _upsert_dns_record_row(
                db,
                zone_id=zone.id,
                subdomain_id=sd.id,
                name=dkim_name,
                record_type=DnsRecordType.TXT,
                content=rec["content"],
            )
            ed.dkim_public_key = dkim_txt
            return {"dkim_record_name": dkim_name}

        if step_name == "issue_ssl_certificate":
            hs = await get_hosting_service()
            # Wait for public DNS (1.1.1.1 + 8.8.8.8) to serve A <fqdn> -> VPS2 IP before ACME
            # so Let's Encrypt/ZeroSSL never hits or caches a premature NXDOMAIN.
            resolved = await providers.powerdns.wait_for_public_a_record(
                fqdn=fqdn,
                expected_ip=providers.powerdns.config.VPS2_PUBLIC_IPV4,
            )
            sd = await get_subdomain()
            if not resolved and sd.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
                # A customer domain may still point elsewhere; do not burn ACME attempts.
                raise RuntimeError(
                    f"El DNS público aún no muestra {fqdn} apuntando al servidor; se reintentará el SSL."
                )
            await providers.cyberpanel.issue_ssl(domain_name=fqdn)
            hs.ssl_status = "ACTIVE"
            hs.ssl_expires_at = utc_now() + timedelta(days=90)
            return {"ssl_status": "ACTIVE"}

        if step_name == "verify_dns_records":
            sd = await get_subdomain()
            if sd.domain_mode == SiteDomainMode.EXTERNAL_EMAIL:
                # Checked later in public DNS (email_dns), once the customer adds the records.
                return {"verified": False, "dns": "customer"}
            zone = await get_zone()
            expected: list[tuple[str, str]] = []
            if limits.includes_hosting:
                expected.append((fqdn, "A"))
                if sd.domain_mode != SiteDomainMode.GONPE_SUBDOMAIN:
                    expected.append((f"www.{fqdn}", "A"))
            if limits.includes_email:
                _es, ed = await get_email_service_and_domain()
                expected.extend(
                    [
                        (fqdn, "MX"),
                        (fqdn, "TXT"),
                        (f"_dmarc.{fqdn}", "TXT"),
                        (f"{ed.dkim_selector}._domainkey.{fqdn}", "TXT"),
                    ]
                )
            check = await providers.powerdns.verify_records_exist(expected, zone=zone.zone_name)
            if not check["verified"]:
                raise RuntimeError(f"Registros DNS faltantes en verificación: {check['missing']}")
            if limits.includes_email:
                _es, ed = await get_email_service_and_domain()
                ed.mx_verified = True
                ed.spf_verified = True
                ed.dkim_verified = True
                ed.dmarc_verified = True
            return check

        if step_name == "verify_web_access":
            hs = await get_hosting_service()
            if hs.site_mode != "STATIC":
                # Ensure the OpenLiteSpeed vhost uses the configured PHP version (not CyberPanel's legacy PHP 7.4 default).
                await providers.cyberpanel.set_php_version(domain_name=fqdn)
            return await providers.wordpress.verify_web_access(
                domain_name=fqdn,
                system_user=hs.cyberpanel_user or "gonpeuser",
                check_wp_db=(hs.site_mode != "STATIC"),
            )

        if step_name == "verify_email_service":
            _es, ed = await get_email_service_and_domain()
            mbs = (
                await db.execute(select(Mailbox).where(Mailbox.email_domain_id == ed.id))
            ).scalars().all()
            if not mbs:
                raise RuntimeError("No hay buzones creados para verificar.")
            user_results = await asyncio.gather(*(
                providers.mailu.get_user(mb.email_address) for mb in mbs
            ))
            for mb, user_info in zip(mbs, user_results, strict=True):
                if not user_info.get("enabled", True):
                    raise RuntimeError(f"El buzón {mb.email_address} no está habilitado en Mailu.")
            return {"verified_mailboxes": len(mbs)}

        if step_name == "finalize_and_notify_customer":
            # Activate services ONLY AFTER all verifications succeeded!
            finish_now = utc_now()
            sd = await get_subdomain()
            sub = await get_subscription()
            sd.status = SubdomainStatus.ACTIVE
            sub.status = SubscriptionStatus.ACTIVE
            sub.current_period_start = finish_now
            sub.current_period_end = finish_now + timedelta(days=30)

            if limits.includes_hosting:
                hs = await get_hosting_service()
                hs.status = ServiceStatus.ACTIVE

            if limits.includes_email:
                es, ed = await get_email_service_and_domain()
                es.status = ServiceStatus.ACTIVE
                mbs = (
                    await db.execute(select(Mailbox).where(Mailbox.email_domain_id == ed.id))
                ).scalars().all()
                for mb in mbs:
                    mb.status = ServiceStatus.ACTIVE

            order.status = OrderStatus.ACTIVE
            # Purge temporary wizard credentials immediately after successful provisioning
            if wizard:
                wizard.encrypted_secrets = None

            await record_audit(
                db,
                action="provisioning.completed",
                resource_type="order",
                resource_id=order.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={
                    "order_ref": order.order_ref,
                    "subdomain_fqdn": fqdn,
                    "order_status": order.status.value,
                },
            )
            # Send activation email via configured SMTP (never fails provisioning if SMTP is unconfigured)
            customer_user = (
                await db.execute(select(User).where(User.id == order.customer.user_id))
            ).scalar_one_or_none() if order.customer else None
            sent_email = False
            if customer_user:
                hosting_ref = await get_hosting_service() if limits.includes_hosting else None
                mb_list: list[str] = []
                if limits.includes_email:
                    _es_ref, ed_ref = await get_email_service_and_domain()
                    mb_list = list(
                        (
                            await db.execute(
                                select(Mailbox.email_address).where(Mailbox.email_domain_id == ed_ref.id)
                            )
                        ).scalars().all()
                    )
                sent_email = await send_provisioning_completed_email(
                    to_email=customer_user.email,
                    full_name=customer_user.full_name,
                    subdomain_fqdn=fqdn,
                    includes_hosting=limits.includes_hosting,
                    site_mode=hosting_ref.site_mode if hosting_ref else "WORDPRESS",
                    wp_admin_user=hosting_ref.wp_admin_user if hosting_ref else None,
                    mailboxes=mb_list,
                )
            return {
                "notified": sent_email,
                "notification_status": "SENT" if sent_email else "SMTP_NOT_CONFIGURED",
                "activated_at": finish_now.isoformat(),
            }

        raise RuntimeError(f"Paso de aprovisionamiento desconocido: {step_name}")

    # Execute steps sequentially, skipping already COMPLETED steps (idempotent resume)
    for step in steps:
        if step.status == ProvisioningJobStatus.COMPLETED:
            continue

        step.status = ProvisioningJobStatus.RUNNING
        step.attempts += 1
        step.started_at = utc_now()
        step.error_detail = None
        await db.commit()

        try:
            meta = await run_step(step.step_name)
            step.status = ProvisioningJobStatus.COMPLETED
            step.output_meta = meta
            step.finished_at = utc_now()
            await db.commit()
        except Exception as exc:
            err_msg = str(exc)
            step.status = ProvisioningJobStatus.FAILED
            step.error_detail = err_msg[:1000]
            step.finished_at = utc_now()

            job.status = ProvisioningJobStatus.FAILED
            job.error_summary = f"Falló en paso '{step.step_name}': {err_msg[:500]}"
            job.finished_at = utc_now()
            if order.status == OrderStatus.PROVISIONING:
                order.status = OrderStatus.PROVISIONING_FAILED

            await record_audit(
                db,
                action="provisioning.step_failed",
                resource_type="provisioning_job",
                resource_id=job.id,
                actor=actor,
                actor_ip=actor_ip,
                after_state={"step": step.step_name, "error": err_msg[:300]},
            )
            await db.commit()
            return job

    job.status = ProvisioningJobStatus.COMPLETED
    job.finished_at = utc_now()
    await db.commit()
    return job
