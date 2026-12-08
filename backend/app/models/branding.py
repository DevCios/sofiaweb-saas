from datetime import datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now


class PlatformBranding(Base):
    """One persisted brand per installed GON.PE platform copy."""

    __tablename__ = "platform_branding"

    key: Mapped[str] = mapped_column(String(32), primary_key=True, default="global")
    brand_name: Mapped[str] = mapped_column(String(80), nullable=False, default="GON.PE")
    tagline: Mapped[str] = mapped_column(String(160), nullable=False, default="Dominio y hosting")
    primary_color: Mapped[str] = mapped_column(String(7), nullable=False, default="#4f39f6")
    accent_color: Mapped[str] = mapped_column(String(7), nullable=False, default="#111827")
    support_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    support_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    footer_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="Plataforma SaaS de dominios, hosting web y correo empresarial.",
    )
    logo_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
