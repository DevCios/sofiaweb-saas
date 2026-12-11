from datetime import datetime
import uuid

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ReservationStatus, SiteDomainMode, SubdomainStatus
from app.db.base import Base, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin


class Subdomain(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    """The name a plan's site and email live on.

    Either a gon.pe subdomain (label set, records in the gon.pe zone) or a full
    domain (label NULL, records in its own PowerDNS zone named after the fqdn).
    """

    __tablename__ = "subdomains"

    # Only gon.pe subdomains have a label; full domains keep it NULL.
    label: Mapped[str | None] = mapped_column(String(63), unique=True, index=True, nullable=True)
    fqdn: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    domain_mode: Mapped[SiteDomainMode] = mapped_column(
        SAEnum(SiteDomainMode, name="site_domain_mode", native_enum=False),
        default=SiteDomainMode.GONPE_SUBDOMAIN,
        server_default=SiteDomainMode.GONPE_SUBDOMAIN.value,
        nullable=False,
    )
    # Set once public DNS shows the domain delegated to the platform nameservers.
    delegation_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delegation_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delegation_last_result: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    status: Mapped[SubdomainStatus] = mapped_column(
        SAEnum(SubdomainStatus, name="subdomain_status", native_enum=False),
        default=SubdomainStatus.RESERVED,
        nullable=False,
        index=True,
    )

    customer: Mapped["Customer | None"] = relationship(back_populates="subdomains")


class SubdomainReservation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "subdomain_reservations"
    __table_args__ = (
        Index(
            "uq_active_subdomain_reservation_label",
            "label",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    label: Mapped[str] = mapped_column(String(63), index=True, nullable=False)
    fqdn: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    reservation_token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[ReservationStatus] = mapped_column(
        SAEnum(ReservationStatus, name="reservation_status", native_enum=False),
        default=ReservationStatus.ACTIVE,
        nullable=False,
        index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReservedSubdomain(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "reserved_subdomains"

    label: Mapped[str] = mapped_column(String(63), unique=True, index=True, nullable=False)
    reason: Mapped[str] = mapped_column(String(100), nullable=False)  # SYSTEM / BRAND / BLOCKED_WORD
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
