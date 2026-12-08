import hmac
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_client_ip, require_roles
from app.core.config import settings
from app.core.enums import ServiceStatus, UserRole
from app.db.base import utc_now
from app.db.session import get_db
from app.models.operations import AuditLog, Backup
from app.models.service import EmailDomain, EmailService, HostingService, Mailbox, Server
from app.models.subdomain import Subdomain
from app.models.user import User
from app.modules.audit.service import record_audit
from app.modules.operations.schemas import (
    AuditLogOut,
    BackupOut,
    BackupRecordCreate,
    MailAbuseEvaluationOut,
    MailAbuseReportRequest,
    ServerAlertOut,
    ServerHeartbeatRequest,
    ServerOut,
    ServiceActionRequest,
)
from app.modules.provisioning.providers import ProvisioningProviders, get_provisioning_providers

router = APIRouter(prefix="/admin", tags=["Operación, Seguridad y Monitoreo"])


def _compute_server_alerts(srv: Server) -> list[ServerAlertOut]:
    alerts: list[ServerAlertOut] = []
    meta = srv.capacity_meta or {}
    cpu = meta.get("cpu_pct")
    ram = meta.get("ram_pct")
    disk = meta.get("disk_pct")
    mail_q = meta.get("mail_queue_depth", 0)
    dnsbl = meta.get("dnsbl_listed") or []

    if isinstance(cpu, (int, float)):
        if cpu >= 90:
            alerts.append(ServerAlertOut(severity="CRITICAL", code="HIGH_CPU", message=f"CPU crítica al {cpu:.1f}%"))
        elif cpu >= 80:
            alerts.append(ServerAlertOut(severity="WARNING", code="HIGH_CPU", message=f"CPU elevada al {cpu:.1f}%"))
    if isinstance(ram, (int, float)):
        if ram >= 90:
            alerts.append(ServerAlertOut(severity="CRITICAL", code="HIGH_RAM", message=f"Memoria RAM crítica al {ram:.1f}%"))
        elif ram >= 85:
            alerts.append(ServerAlertOut(severity="WARNING", code="HIGH_RAM", message=f"Memoria RAM elevada al {ram:.1f}%"))
    if isinstance(disk, (int, float)):
        if disk >= 90:
            alerts.append(ServerAlertOut(severity="CRITICAL", code="HIGH_DISK", message=f"Disco crítico al {disk:.1f}%"))
        elif disk >= 80:
            alerts.append(ServerAlertOut(severity="WARNING", code="HIGH_DISK", message=f"Uso de disco al {disk:.1f}%"))
    if isinstance(mail_q, int) and mail_q >= 100:
        alerts.append(
            ServerAlertOut(
                severity="WARNING" if mail_q < 300 else "CRITICAL",
                code="MAIL_QUEUE_SPIKE",
                message=f"Cola de correo saliente con {mail_q} mensajes pendientes",
            )
        )
    if dnsbl:
        alerts.append(
            ServerAlertOut(
                severity="CRITICAL",
                code="IP_DNSBL_LISTED",
                message=f"IP listada en listas negras DNSBL: {', '.join(dnsbl)}",
            )
        )
    return alerts


def _serialize_server(srv: Server) -> ServerOut:
    return ServerOut(
        id=srv.id,
        code=srv.code,
        name=srv.name,
        role=srv.role,
        hostname=srv.hostname,
        public_ipv4=srv.public_ipv4,
        mail_outbound_ipv4=srv.mail_outbound_ipv4,
        wg_ipv4=srv.wg_ipv4,
        is_active=srv.is_active,
        health_status=srv.health_status,
        capacity_meta=srv.capacity_meta,
        last_heartbeat_at=srv.last_heartbeat_at,
        alerts=_compute_server_alerts(srv),
    )


@router.post("/services/hosting/{hosting_id}/suspend")
async def suspend_hosting_service(
    hosting_id: UUID,
    payload: ServiceActionRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    row = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(HostingService.id == hosting_id, HostingService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio hosting no encontrado.")

    hs, fqdn = row
    prev_status = hs.status.value
    await providers.cyberpanel.set_website_status(domain_name=fqdn, suspend=True)
    hs.status = ServiceStatus.SUSPENDED

    await record_audit(
        db,
        action="admin.hosting.suspend",
        resource_type="hosting_service",
        resource_id=hs.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"status": prev_status},
        after_state={"status": hs.status.value, "reason": payload.reason, "fqdn": fqdn},
    )
    await db.commit()
    return {"status": hs.status.value, "fqdn": fqdn}


@router.post("/services/hosting/{hosting_id}/reactivate")
async def reactivate_hosting_service(
    hosting_id: UUID,
    payload: ServiceActionRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    row = (
        await db.execute(
            select(HostingService, Subdomain.fqdn)
            .join(Subdomain, Subdomain.id == HostingService.subdomain_id)
            .where(HostingService.id == hosting_id, HostingService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio hosting no encontrado.")

    hs, fqdn = row
    prev_status = hs.status.value
    await providers.cyberpanel.set_website_status(domain_name=fqdn, suspend=False)
    hs.status = ServiceStatus.ACTIVE

    await record_audit(
        db,
        action="admin.hosting.reactivate",
        resource_type="hosting_service",
        resource_id=hs.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"status": prev_status},
        after_state={"status": hs.status.value, "reason": payload.reason, "fqdn": fqdn},
    )
    await db.commit()
    return {"status": hs.status.value, "fqdn": fqdn}


@router.post("/services/email/{email_service_id}/suspend")
async def suspend_email_service(
    email_service_id: UUID,
    payload: ServiceActionRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    row = (
        await db.execute(
            select(EmailService, EmailDomain)
            .join(EmailDomain, EmailDomain.email_service_id == EmailService.id)
            .where(EmailService.id == email_service_id, EmailService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio de correo no encontrado.")

    es, ed = row
    mbs = (
        await db.execute(select(Mailbox).where(Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None)))
    ).scalars().all()

    suspended_emails: list[str] = []
    for mb in mbs:
        await providers.mailu.update_user(email=mb.email_address, enabled=False)
        mb.status = ServiceStatus.SUSPENDED
        suspended_emails.append(mb.email_address)

    prev_status = es.status.value
    es.status = ServiceStatus.SUSPENDED
    await record_audit(
        db,
        action="admin.email.suspend",
        resource_type="email_service",
        resource_id=es.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"status": prev_status},
        after_state={
            "status": es.status.value,
            "reason": payload.reason,
            "domain": ed.domain_name,
            "mailboxes": suspended_emails,
        },
    )
    await db.commit()
    return {"status": es.status.value, "domain": ed.domain_name, "suspended_mailboxes": suspended_emails}


@router.post("/services/email/{email_service_id}/reactivate")
async def reactivate_email_service(
    email_service_id: UUID,
    payload: ServiceActionRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    row = (
        await db.execute(
            select(EmailService, EmailDomain)
            .join(EmailDomain, EmailDomain.email_service_id == EmailService.id)
            .where(EmailService.id == email_service_id, EmailService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio de correo no encontrado.")

    es, ed = row
    mbs = (
        await db.execute(select(Mailbox).where(Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None)))
    ).scalars().all()

    reactivated: list[str] = []
    for mb in mbs:
        await providers.mailu.update_user(email=mb.email_address, enabled=True)
        mb.status = ServiceStatus.ACTIVE
        reactivated.append(mb.email_address)

    prev_status = es.status.value
    es.status = ServiceStatus.ACTIVE
    es.reputation_status = "GOOD"
    await record_audit(
        db,
        action="admin.email.reactivate",
        resource_type="email_service",
        resource_id=es.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        before_state={"status": prev_status},
        after_state={"status": es.status.value, "reason": payload.reason, "domain": ed.domain_name},
    )
    await db.commit()
    return {"status": es.status.value, "domain": ed.domain_name, "reactivated_mailboxes": reactivated}


@router.post(
    "/email-services/{email_service_id}/report-abuse",
    response_model=MailAbuseEvaluationOut,
)
async def evaluate_mail_abuse(
    email_service_id: UUID,
    payload: MailAbuseReportRequest,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    providers: ProvisioningProviders = Depends(get_provisioning_providers),
    db: AsyncSession = Depends(get_db),
) -> MailAbuseEvaluationOut:
    """Automatic outbound email abuse protection to safeguard shared VPS 2 IP reputation."""
    row = (
        await db.execute(
            select(EmailService, EmailDomain)
            .join(EmailDomain, EmailDomain.email_service_id == EmailService.id)
            .where(EmailService.id == email_service_id, EmailService.deleted_at.is_(None))
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servicio de correo no encontrado.")

    es, ed = row
    triggered: list[str] = []
    if payload.bounce_rate_pct >= 10.0:
        triggered.append(f"bounce_rate_pct={payload.bounce_rate_pct}% >= 10%")
    if payload.sent_last_hour > es.hourly_send_limit:
        triggered.append(f"sent_last_hour={payload.sent_last_hour} > limit {es.hourly_send_limit}")
    if payload.invalid_recipients_count >= 25:
        triggered.append(f"invalid_recipients={payload.invalid_recipients_count} >= 25")
    if payload.spam_complaints >= 3:
        triggered.append(f"spam_complaints={payload.spam_complaints} >= 3")

    suspended_list: list[str] = []
    action_taken = "MONITORED"

    if triggered:
        if payload.mailbox_id:
            target_mbs = (
                await db.execute(
                    select(Mailbox).where(
                        Mailbox.id == payload.mailbox_id,
                        Mailbox.email_domain_id == ed.id,
                    )
                )
            ).scalars().all()
            es.reputation_status = "RESTRICTED"
            action_taken = "MAILBOX_AUTO_SUSPENDED"
        else:
            target_mbs = (
                await db.execute(
                    select(Mailbox).where(Mailbox.email_domain_id == ed.id, Mailbox.deleted_at.is_(None))
                )
            ).scalars().all()
            es.status = ServiceStatus.SUSPENDED
            es.reputation_status = "SUSPENDED"
            action_taken = "DOMAIN_AUTO_SUSPENDED"

        for mb in target_mbs:
            await providers.mailu.update_user(email=mb.email_address, enabled=False)
            mb.status = ServiceStatus.SUSPENDED
            suspended_list.append(mb.email_address)

        await record_audit(
            db,
            action="email.abuse.auto_suspended",
            resource_type="email_service",
            resource_id=es.id,
            actor=admin,
            actor_ip=get_client_ip(request),
            after_state={
                "domain": ed.domain_name,
                "action_taken": action_taken,
                "triggered_rules": triggered,
                "suspended_mailboxes": suspended_list,
                "notes": payload.notes,
            },
        )
        await db.commit()

    return MailAbuseEvaluationOut(
        email_service_id=es.id,
        domain_name=ed.domain_name,
        action_taken=action_taken,
        reputation_status=es.reputation_status,
        suspended_mailboxes=suspended_list,
        triggered_rules=triggered,
    )


@router.get("/servers", response_model=list[ServerOut])
async def admin_list_servers(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[ServerOut]:
    rows = (await db.execute(select(Server).order_by(Server.code.asc()))).scalars().all()
    return [_serialize_server(s) for s in rows]


@router.post("/servers/{server_code}/heartbeat", response_model=ServerOut)
async def admin_server_heartbeat(
    server_code: str,
    payload: ServerHeartbeatRequest,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> ServerOut:
    return await _update_server_heartbeat(server_code, payload, db, admin)


@router.post("/servers/{server_code}/heartbeat/agent", response_model=ServerOut)
async def server_agent_heartbeat(
    server_code: str,
    payload: ServerHeartbeatRequest,
    heartbeat_token: str | None = Header(default=None, alias="X-GONPE-Heartbeat-Token"),
    db: AsyncSession = Depends(get_db),
) -> ServerOut:
    expected_tokens = {
        "VPS1_APP": settings.HEARTBEAT_TOKEN_VPS1.strip(),
        "VPS2_HOSTING": settings.HEARTBEAT_TOKEN_VPS2.strip(),
    }
    expected_token = expected_tokens.get(server_code)
    if not expected_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Heartbeat no configurado para este servidor.",
        )
    if not heartbeat_token or not hmac.compare_digest(heartbeat_token, expected_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de heartbeat inválido.")
    return await _update_server_heartbeat(server_code, payload, db, None)


async def _update_server_heartbeat(
    server_code: str,
    payload: ServerHeartbeatRequest,
    db: AsyncSession,
    admin: User | None,
) -> ServerOut:
    srv = (await db.execute(select(Server).where(Server.code == server_code))).scalar_one_or_none()
    if not srv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Servidor no encontrado.")

    srv.capacity_meta = {
        "cpu_pct": payload.cpu_pct,
        "ram_pct": payload.ram_pct,
        "disk_pct": payload.disk_pct,
        "mail_queue_depth": payload.mail_queue_depth,
        "dnsbl_listed": payload.dnsbl_listed,
    }
    if payload.public_ipv4:
        srv.public_ipv4 = payload.public_ipv4
    if payload.mail_outbound_ipv4 is not None:
        srv.mail_outbound_ipv4 = payload.mail_outbound_ipv4
    srv.last_heartbeat_at = utc_now()

    alerts = _compute_server_alerts(srv)
    if any(a.severity == "CRITICAL" for a in alerts):
        srv.health_status = "CRITICAL"
    elif any(a.severity == "WARNING" for a in alerts):
        srv.health_status = "DEGRADED"
    else:
        srv.health_status = "HEALTHY"

    if srv.health_status == "CRITICAL":
        await record_audit(
            db,
            action="server.alert.critical",
            resource_type="server",
            resource_id=srv.id,
            actor=admin,
            after_state={
                "code": srv.code,
                "alerts": [a.model_dump() for a in alerts],
            },
        )
    await db.commit()
    return _serialize_server(srv)


@router.get("/backups", response_model=list[BackupOut])
async def admin_list_backups(
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[BackupOut]:
    rows = (await db.execute(select(Backup).order_by(Backup.created_at.desc()).limit(100))).scalars().all()
    return [BackupOut.model_validate(b) for b in rows]


@router.post("/backups/record", response_model=BackupOut, status_code=status.HTTP_201_CREATED)
async def admin_record_backup(
    payload: BackupRecordCreate,
    request: Request,
    admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> BackupOut:
    server_id: UUID | None = None
    if payload.server_code:
        srv = (
            await db.execute(select(Server).where(Server.code == payload.server_code))
        ).scalar_one_or_none()
        if srv:
            server_id = srv.id

    backup = Backup(
        server_id=server_id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        storage_path=payload.storage_path,
        size_bytes=payload.size_bytes,
        checksum_sha256=payload.checksum_sha256.lower(),
        status="COMPLETED",
        retention_until=utc_now() + timedelta(days=payload.retention_days),
    )
    db.add(backup)
    await db.flush()
    await record_audit(
        db,
        action="admin.backup.recorded",
        resource_type="backup",
        resource_id=backup.id,
        actor=admin,
        actor_ip=get_client_ip(request),
        after_state={"target_type": backup.target_type.value, "storage_path": backup.storage_path},
    )
    await db.commit()
    await db.refresh(backup)
    return BackupOut.model_validate(backup)


@router.get("/audit-logs", response_model=list[AuditLogOut])
async def admin_list_audit_logs(
    action: str | None = None,
    resource_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    _admin: User = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT)),
    db: AsyncSession = Depends(get_db),
) -> list[AuditLogOut]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    rows = (await db.execute(stmt)).scalars().all()
    return [AuditLogOut.model_validate(r) for r in rows]
