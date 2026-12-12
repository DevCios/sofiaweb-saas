from datetime import datetime
from decimal import Decimal
import uuid

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import DomainStatus
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Domain(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A customer domain registered (or being registered) through Namecheap."""

    __tablename__ = "domains"

    domain_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    status: Mapped[DomainStatus] = mapped_column(
        SAEnum(DomainStatus, name="domain_status", native_enum=False),
        default=DomainStatus.PENDING_PAYMENT,
        nullable=False,
        index=True,
    )
    years: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Price snapshot at order time
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    commission_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    sale_price_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    usd_to_pen_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    price_pen: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    # Contact sent to Namecheap (Registrant/Tech/Admin/AuxBilling)
    registrant_contact: Mapped[dict] = mapped_column(JSON, nullable=False)

    # Namecheap registration result
    namecheap_domain_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    namecheap_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    namecheap_transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    charged_amount_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    # When we pointed the domain at the platform nameservers through the Namecheap
    # API (a domain bought alone that later backs a plan).
    nameservers_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    registration_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    customer: Mapped["Customer"] = relationship()
    order: Mapped["Order"] = relationship()
