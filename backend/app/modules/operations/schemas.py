from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import BackupTargetType, ServerRole


class ServiceActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=250)


class MailAbuseReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mailbox_id: UUID | None = None
    bounce_rate_pct: float = Field(ge=0.0, le=100.0)
    sent_last_hour: int = Field(ge=0)
    invalid_recipients_count: int = Field(default=0, ge=0)
    spam_complaints: int = Field(default=0, ge=0)
    notes: str | None = Field(default=None, max_length=300)


class MailAbuseEvaluationOut(BaseModel):
    email_service_id: UUID
    domain_name: str
    action_taken: str
    reputation_status: str
    suspended_mailboxes: list[str]
    triggered_rules: list[str]


class ServerHeartbeatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cpu_pct: float = Field(ge=0.0, le=100.0)
    ram_pct: float = Field(ge=0.0, le=100.0)
    disk_pct: float = Field(ge=0.0, le=100.0)
    mail_queue_depth: int = Field(default=0, ge=0)
    dnsbl_listed: list[str] = Field(default_factory=list)
    public_ipv4: str | None = Field(default=None, max_length=45)
    mail_outbound_ipv4: str | None = Field(default=None, max_length=45)


class ServerAlertOut(BaseModel):
    severity: str  # WARNING | CRITICAL
    code: str
    message: str


class ServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    role: ServerRole
    hostname: str
    public_ipv4: str
    mail_outbound_ipv4: str | None
    wg_ipv4: str | None
    is_active: bool
    health_status: str
    capacity_meta: dict | None
    last_heartbeat_at: datetime | None
    alerts: list[ServerAlertOut] = Field(default_factory=list)


class BackupRecordCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_code: str | None = Field(default=None, max_length=40)
    target_type: BackupTargetType
    target_id: str | None = Field(default=None, max_length=128)
    storage_path: str = Field(min_length=3, max_length=500)
    size_bytes: int = Field(ge=0)
    checksum_sha256: str = Field(min_length=64, max_length=64)
    retention_days: int = Field(default=30, ge=1, le=365)


class BackupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    server_id: UUID | None
    target_type: BackupTargetType
    target_id: str | None
    storage_path: str
    size_bytes: int
    checksum_sha256: str | None
    status: str
    retention_until: datetime | None
    created_at: datetime


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    actor_user_id: UUID | None
    actor_role: str | None
    actor_ip: str | None
    action: str
    resource_type: str
    resource_id: str | None
    before_state: dict | None
    after_state: dict | None
    correlation_id: str | None
    created_at: datetime
