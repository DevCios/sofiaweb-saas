from datetime import datetime
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import DnsRecordType, ServerRole, ServiceStatus
from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin


class Server(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "servers"

    code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[ServerRole] = mapped_column(
        SAEnum(ServerRole, name="server_role", native_enum=False),
        nullable=False,
        index=True,
    )
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    public_ipv4: Mapped[str] = mapped_column(String(45), nullable=False)
    mail_outbound_ipv4: Mapped[str | None] = mapped_column(String(45), nullable=True)
    wg_ipv4: Mapped[str | None] = mapped_column(String(45), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="UNKNOWN", nullable=False)
    capacity_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HostingService(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "hosting_services"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    subdomain_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subdomains.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
        index=True,
    )
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("servers.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status: Mapped[ServiceStatus] = mapped_column(
        SAEnum(ServiceStatus, name="service_status", native_enum=False),
        default=ServiceStatus.PENDING,
        nullable=False,
        index=True,
    )
    site_mode: Mapped[str] = mapped_column(String(16), default="WORDPRESS", nullable=False)
    cyberpanel_user: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cyberpanel_package: Mapped[str | None] = mapped_column(String(64), nullable=True)
    db_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    db_user: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wp_admin_user: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wp_site_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    wp_theme: Mapped[str | None] = mapped_column(String(100), nullable=True)
    wp_release_channel: Mapped[str] = mapped_column(String(16), default="stable", nullable=False, index=True)
    wp_core_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    wp_shared_core: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ssl_status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
    ssl_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disk_quota_mb: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    disk_used_mb: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class EmailService(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "email_services"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    subdomain_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subdomains.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
        index=True,
    )
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("servers.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status: Mapped[ServiceStatus] = mapped_column(
        SAEnum(ServiceStatus, name="email_service_status", native_enum=False),
        default=ServiceStatus.PENDING,
        nullable=False,
        index=True,
    )
    max_mailboxes: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    quota_per_mailbox_mb: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    total_quota_mb: Mapped[int] = mapped_column(Integer, default=5120, nullable=False)
    max_aliases: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    hourly_send_limit: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    daily_send_limit: Mapped[int] = mapped_column(Integer, default=200, nullable=False)
    reputation_status: Mapped[str] = mapped_column(String(32), default="GOOD", nullable=False)


class EmailDomain(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "email_domains"

    email_service_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_services.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    domain_name: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    mailu_synced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dkim_selector: Mapped[str] = mapped_column(String(64), default="dkim", nullable=False)
    dkim_public_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    spf_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dkim_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dmarc_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mx_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Last public DNS check of the mail records (domains whose DNS the customer keeps).
    dns_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Mailbox(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "mailboxes"

    email_domain_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_domains.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    local_part: Mapped[str] = mapped_column(String(64), nullable=False)
    email_address: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(140), nullable=True)
    quota_mb: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    used_mb: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[ServiceStatus] = mapped_column(
        SAEnum(ServiceStatus, name="mailbox_status", native_enum=False),
        default=ServiceStatus.PENDING,
        nullable=False,
        index=True,
    )
    mailu_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailAlias(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "email_aliases"

    email_domain_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("email_domains.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    destination_emails: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DnsZone(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dns_zones"

    zone_name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("servers.id", ondelete="SET NULL"),
        nullable=True,
    )
    serial: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    secondary_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DnsRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dns_records"

    zone_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dns_zones.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subdomain_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subdomains.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    record_type: Mapped[DnsRecordType] = mapped_column(
        SAEnum(DnsRecordType, name="dns_record_type", native_enum=False),
        nullable=False,
    )
    ttl: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    managed_by_service: Mapped[str] = mapped_column(String(32), default="SYSTEM", nullable=False)
    sync_status: Mapped[str] = mapped_column(String(32), default="PENDING", nullable=False)
