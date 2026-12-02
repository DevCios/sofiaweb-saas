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
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import WpComponentType, WpReleaseChannel, WpRolloutStatus
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class WpReleaseArtifact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned WordPress Core or Base Plugin artifact managed centrally for shared VPS 2 hosting."""

    __tablename__ = "wp_release_artifacts"
    __table_args__ = (
        UniqueConstraint("component_type", "slug", "version", name="uq_wp_release_component_slug_ver"),
    )

    component_type: Mapped[WpComponentType] = mapped_column(
        SAEnum(WpComponentType, name="wp_component_type", native_enum=False),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active_canary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_active_stable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="STAGED", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    staged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WpRolloutJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Audit & execution record for a centralized Core or Base Plugin rollout/rollback."""

    __tablename__ = "wp_rollout_jobs"

    component_type: Mapped[WpComponentType] = mapped_column(
        SAEnum(WpComponentType, name="wp_rollout_component_type", native_enum=False),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_version: Mapped[str] = mapped_column(String(40), nullable=False)
    previous_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    channel: Mapped[WpReleaseChannel] = mapped_column(
        SAEnum(WpReleaseChannel, name="wp_release_channel", native_enum=False),
        nullable=False,
        index=True,
    )
    status: Mapped[WpRolloutStatus] = mapped_column(
        SAEnum(WpRolloutStatus, name="wp_rollout_status", native_enum=False),
        default=WpRolloutStatus.PENDING,
        nullable=False,
        index=True,
    )
    total_tenants: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    succeeded_tenants: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_tenants: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    triggered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
