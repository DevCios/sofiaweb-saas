import asyncio
from decimal import Decimal
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums import BillingCycle, PlanType, ServerRole, UserRole, WpComponentType
from app.core.security import hash_password
from app.db.base import utc_now
from app.db.session import AsyncSessionLocal
from app.models.plan import Plan, PlanFeature
from app.models.service import DnsZone, Server
from app.models.subdomain import ReservedSubdomain
from app.models.user import User
from app.models.wordpress_release import WpReleaseArtifact
from app.modules.subdomains.validator import CORE_BLOCKED_SUBSTRINGS, CORE_RESERVED_LABELS

INITIAL_PLANS: list[dict] = [
    {
        "code": "GON_CORREO",
        "name": "Correo Empresarial",
        "tagline": "Identidad profesional con tu propio subdominio gon.pe",
        "description": "Ideal para profesionales y negocios que necesitan correos corporativos seguros sin hosting web.",
        "plan_type": PlanType.EMAIL,
        "billing_cycle": BillingCycle.MONTHLY,
        "price_pen": Decimal("19.90"),
        "includes_hosting": False,
        "includes_email": True,
        "is_featured": False,
        "sort_order": 1,
        "features": [
            ("max_mailboxes", "Hasta 5 buzones empresariales", 5, None, None),
            ("quota_per_mailbox_mb", "2 GB por buzón (10 GB total)", 2048, None, None),
            ("total_mail_quota_mb", "Cuota total de correo 10 GB", 10240, None, None),
            ("max_aliases", "Hasta 5 alias de correo", 5, None, None),
            ("hourly_send_limit", "Límite de envío: 40 correos/hora", 40, None, None),
            ("daily_send_limit", "Límite de envío: 200 correos/día", 200, None, None),
            ("email_security", "SPF, DKIM, DMARC y Webmail TLS", None, "Incluido", True),
        ],
    },
    {
        "code": "GON_WEB",
        "name": "Web WordPress",
        "tagline": "Tu página web WordPress lista en minutos",
        "description": "Hosting WordPress optimizado sobre OpenLiteSpeed con base de datos dedicada y certificado SSL.",
        "plan_type": PlanType.HOSTING,
        "billing_cycle": BillingCycle.MONTHLY,
        "price_pen": Decimal("29.90"),
        "includes_hosting": True,
        "includes_email": False,
        "is_featured": False,
        "sort_order": 2,
        "features": [
            ("max_disk_mb", "5 GB almacenamiento SSD NVMe", 5120, None, None),
            ("wp_allowed", "Instalación WordPress automatizada", None, "WP-CLI", True),
            ("ssl_included", "Certificado SSL HTTPS automático", None, "Let's Encrypt", True),
            ("db_isolated", "Base de datos MariaDB independiente", None, "1 BD dedicada", True),
            ("backups_policy", "Respaldos automáticos semanales", None, "Semanal", True),
        ],
    },
    {
        "code": "GON_NEGOCIO",
        "name": "Plan Negocio",
        "tagline": "WordPress + Correo Empresarial en un solo paquete",
        "description": "La combinación más elegida para pymes: sitio web profesional y cuentas corporativas bajo tu subdominio.",
        "plan_type": PlanType.BUNDLE,
        "billing_cycle": BillingCycle.MONTHLY,
        "price_pen": Decimal("44.90"),
        "includes_hosting": True,
        "includes_email": True,
        "is_featured": True,
        "sort_order": 3,
        "features": [
            ("max_disk_mb", "10 GB almacenamiento SSD NVMe", 10240, None, None),
            ("wp_allowed", "WordPress optimizado + OpenLiteSpeed", None, "Incluido", True),
            ("max_mailboxes", "Hasta 5 buzones empresariales", 5, None, None),
            ("quota_per_mailbox_mb", "2 GB por buzón (10 GB total)", 2048, None, None),
            ("total_mail_quota_mb", "Cuota total de correo 10 GB", 10240, None, None),
            ("max_aliases", "Hasta 10 alias de correo", 10, None, None),
            ("hourly_send_limit", "Límite de envío: 60 correos/hora", 60, None, None),
            ("daily_send_limit", "Límite de envío: 300 correos/día", 300, None, None),
            ("ssl_included", "SSL HTTPS + SPF/DKIM/DMARC", None, "Incluido", True),
        ],
    },
    {
        "code": "GON_EMPRESA",
        "name": "Plan Empresa Pro",
        "tagline": "Máxima capacidad web y correo para equipos en crecimiento",
        "description": "Recursos ampliados, mayor cuota de buzones, respaldo diario y prioridad operativa.",
        "plan_type": PlanType.BUNDLE,
        "billing_cycle": BillingCycle.MONTHLY,
        "price_pen": Decimal("79.90"),
        "includes_hosting": True,
        "includes_email": True,
        "is_featured": False,
        "sort_order": 4,
        "features": [
            ("max_disk_mb", "25 GB almacenamiento SSD NVMe", 25600, None, None),
            ("wp_allowed", "WordPress alto rendimiento + caché", None, "Incluido", True),
            ("max_mailboxes", "Hasta 15 buzones empresariales", 15, None, None),
            ("quota_per_mailbox_mb", "5 GB por buzón (75 GB total)", 5120, None, None),
            ("total_mail_quota_mb", "Cuota total de correo 75 GB", 76800, None, None),
            ("max_aliases", "Hasta 25 alias de correo", 25, None, None),
            ("hourly_send_limit", "Límite de envío: 100 correos/hora", 100, None, None),
            ("daily_send_limit", "Límite de envío: 600 correos/día", 600, None, None),
            ("backups_policy", "Respaldos automáticos diarios", None, "Diario", True),
        ],
    },
]


async def seed_database(db: AsyncSession) -> None:
    # 1. Seed 4 initial editable plans
    for plan_data in INITIAL_PLANS:
        existing = (
            await db.execute(select(Plan).where(Plan.code == plan_data["code"]))
        ).scalar_one_or_none()
        if existing:
            continue
        plan = Plan(
            code=plan_data["code"],
            name=plan_data["name"],
            tagline=plan_data["tagline"],
            description=plan_data["description"],
            plan_type=plan_data["plan_type"],
            billing_cycle=plan_data["billing_cycle"],
            currency="PEN",
            price_pen=plan_data["price_pen"],
            includes_hosting=plan_data["includes_hosting"],
            includes_email=plan_data["includes_email"],
            is_featured=plan_data["is_featured"],
            is_active=True,
            sort_order=plan_data["sort_order"],
        )
        for idx, (fkey, label, vint, vstr, vbool) in enumerate(plan_data["features"]):
            plan.features.append(
                PlanFeature(
                    feature_key=fkey,
                    label=label,
                    value_int=vint,
                    value_str=vstr,
                    value_bool=vbool,
                    sort_order=idx,
                )
            )
        db.add(plan)

    # 2. Seed reserved & blocked subdomains
    for label in sorted(CORE_RESERVED_LABELS):
        exists = (
            await db.execute(select(ReservedSubdomain).where(ReservedSubdomain.label == label))
        ).scalar_one_or_none()
        if not exists:
            db.add(ReservedSubdomain(label=label, reason="SYSTEM", notes="Reservado del sistema GON.PE"))

    for word in sorted(CORE_BLOCKED_SUBSTRINGS):
        clean = word.strip("-")
        exists = (
            await db.execute(select(ReservedSubdomain).where(ReservedSubdomain.label == clean))
        ).scalar_one_or_none()
        if not exists:
            db.add(ReservedSubdomain(label=clean, reason="BLOCKED_WORD", notes="Término restringido anti-abuso"))

    # 3. Seed logical servers & primary DNS zone
    for srv_code, srv_name, srv_role, hostname, pub_ip, wg_ip in [
        ("VPS1_APP", "GON.PE Application Server", ServerRole.APP, "app.gon.pe", "0.0.0.0", "10.50.0.1"),
        ("VPS2_HOSTING", "GON.PE Hosting & Mail Server", ServerRole.HOSTING, "srv1.gon.pe", "0.0.0.0", "10.50.0.2"),
    ]:
        exists = (await db.execute(select(Server).where(Server.code == srv_code))).scalar_one_or_none()
        if not exists:
            db.add(
                Server(
                    code=srv_code,
                    name=srv_name,
                    role=srv_role,
                    hostname=hostname,
                    public_ipv4=pub_ip,
                    wg_ipv4=wg_ip,
                    health_status="PENDING_SETUP",
                )
            )

    zone_name = f"{settings.BASE_DOMAIN}."
    if not (await db.execute(select(DnsZone).where(DnsZone.zone_name == zone_name))).scalar_one_or_none():
        db.add(DnsZone(zone_name=zone_name, serial=1))

    # 3b. Seed baseline shared WordPress Core & Base Plugins (ADR-009)
    now = utc_now()
    initial_wp_releases = [
        (WpComponentType.CORE, "wordpress", "WordPress Core", "6.7.2", True, "Versión base compartida read-only"),
        (WpComponentType.PLUGIN, "litespeed-cache", "LiteSpeed Cache", "6.5.2", True, "Caché nativo OpenLiteSpeed"),
        (WpComponentType.PLUGIN, "wp-mail-smtp", "WP Mail SMTP", "4.2.0", True, "Integración SMTP con mail.gon.pe"),
        (
            WpComponentType.PLUGIN,
            "limit-login-attempts-reloaded",
            "Limit Login Attempts Reloaded",
            "2.26.16",
            False,
            "Protección contra fuerza bruta en wp-login.php",
        ),
    ]
    for comp_type, slug, display_name, version, is_mandatory, notes in initial_wp_releases:
        existing_rel = (
            await db.execute(
                select(WpReleaseArtifact).where(
                    WpReleaseArtifact.component_type == comp_type,
                    WpReleaseArtifact.slug == slug,
                    WpReleaseArtifact.version == version,
                )
            )
        ).scalar_one_or_none()
        if not existing_rel:
            db.add(
                WpReleaseArtifact(
                    component_type=comp_type,
                    slug=slug,
                    display_name=display_name,
                    version=version,
                    is_mandatory=is_mandatory,
                    is_active_canary=True,
                    is_active_stable=True,
                    status="PROMOTED",
                    notes=notes,
                    staged_at=now,
                )
            )

    # 4. Seed development SUPER_ADMIN (never uses default password in production)
    admin_email = os.getenv("SEED_ADMIN_EMAIL", "admin@gon.pe").strip().lower()
    admin_password = os.getenv("SEED_ADMIN_PASSWORD")
    if not admin_password and settings.APP_ENV != "production":
        admin_password = "AdminGonPe2026!"

    if admin_password:
        existing_admin = (
            await db.execute(select(User).where(User.email == admin_email))
        ).scalar_one_or_none()
        if not existing_admin:
            db.add(
                User(
                    email=admin_email,
                    password_hash=hash_password(admin_password),
                    full_name="Super Administrador GON.PE",
                    role=UserRole.SUPER_ADMIN,
                    is_active=True,
                )
            )

    await db.commit()


async def main() -> None:
    async with AsyncSessionLocal() as session:
        await seed_database(session)
    print("Seed de GON.PE ejecutado correctamente (4 planes iniciales + reservados + admin dev).")


if __name__ == "__main__":
    asyncio.run(main())
