from datetime import datetime
import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.enums import OrderStatus
from app.modules.wizard.catalog import (
    AUTHORIZED_TEMPLATE_SLUGS,
    RESERVED_EMAIL_LOCAL_PARTS,
    RESERVED_WP_ADMIN_USERS,
    VALID_CATEGORY_CODES,
)

WP_USER_REGEX = re.compile(r"^[a-z][a-z0-9_]{3,31}$")
EMAIL_LOCAL_PART_REGEX = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")


def validate_strong_password(password: str, field_label: str = "La contraseña") -> str:
    if len(password) < 10:
        raise ValueError(f"{field_label} debe tener al menos 10 caracteres.")
    if not any(c.islower() for c in password):
        raise ValueError(f"{field_label} debe incluir al menos una letra minúscula.")
    if not any(c.isupper() for c in password):
        raise ValueError(f"{field_label} debe incluir al menos una letra mayúscula.")
    if not any(c.isdigit() for c in password):
        raise ValueError(f"{field_label} debe incluir al menos un número.")
    return password


class SocialLinksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facebook: str | None = Field(default=None, max_length=255)
    instagram: str | None = Field(default=None, max_length=255)
    whatsapp: str | None = Field(default=None, max_length=60)
    linkedin: str | None = Field(default=None, max_length=255)
    tiktok: str | None = Field(default=None, max_length=255)


class WordPressConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    site_title: str = Field(min_length=2, max_length=120)
    business_name: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=500)
    business_category: str = Field(min_length=2, max_length=64)
    template_slug: str = Field(min_length=2, max_length=64)
    contact_name: str | None = Field(default=None, max_length=120)
    business_address: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=40)
    contact_email: EmailStr
    social_links: SocialLinksIn = Field(default_factory=SocialLinksIn)
    wp_admin_user: str = Field(min_length=4, max_length=32)
    wp_admin_password: str | None = Field(default=None, max_length=128)

    @field_validator("business_category")
    @classmethod
    def check_category(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in VALID_CATEGORY_CODES:
            raise ValueError("Categoría comercial no válida.")
        return val

    @field_validator("template_slug")
    @classmethod
    def check_template(cls, v: str) -> str:
        val = v.strip().lower()
        if val not in AUTHORIZED_TEMPLATE_SLUGS:
            raise ValueError("La plantilla seleccionada no pertenece al catálogo autorizado de GON.PE.")
        return val

    @field_validator("wp_admin_user")
    @classmethod
    def check_wp_admin_user(cls, v: str) -> str:
        val = v.strip().lower()
        if val in RESERVED_WP_ADMIN_USERS:
            raise ValueError("Por seguridad, ese nombre de usuario administrador no está permitido.")
        if not WP_USER_REGEX.match(val):
            raise ValueError(
                "El usuario administrador debe iniciar con letra minúscula y usar solo letras, números o '_' (4-32 caracteres)."
            )
        return val

    @field_validator("wp_admin_password")
    @classmethod
    def check_wp_password(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        return validate_strong_password(v, "La contraseña de WordPress")


class WordPressConfigOut(BaseModel):
    site_title: str
    business_name: str
    description: str
    business_category: str
    template_slug: str
    contact_name: str | None = None
    business_address: str | None = None
    contact_phone: str | None = None
    contact_email: str
    social_links: SocialLinksIn = Field(default_factory=SocialLinksIn)
    wp_admin_user: str
    has_admin_password: bool


class MailboxConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local_part: str = Field(min_length=2, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)
    quota_mb: int = Field(ge=128)
    password: str | None = Field(default=None, max_length=128)

    @field_validator("local_part")
    @classmethod
    def check_local_part(cls, v: str) -> str:
        val = v.strip().lower()
        if "@" in val:
            val = val.split("@", 1)[0]
        if val in RESERVED_EMAIL_LOCAL_PARTS:
            raise ValueError(f"La dirección '{val}' está reservada por el sistema de correo.")
        if not EMAIL_LOCAL_PART_REGEX.match(val) or ".." in val:
            raise ValueError(
                "El nombre de buzón solo puede contener letras minúsculas, números, '.', '_' o '-'."
            )
        return val

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        return validate_strong_password(v, "La contraseña del buzón")


class EmailAliasConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_local_part: str = Field(min_length=2, max_length=64)
    destinations: list[EmailStr] = Field(min_length=1, max_length=10)

    @field_validator("source_local_part")
    @classmethod
    def check_source(cls, v: str) -> str:
        val = v.strip().lower()
        if "@" in val:
            val = val.split("@", 1)[0]
        if val in RESERVED_EMAIL_LOCAL_PARTS:
            raise ValueError(f"El alias '{val}' está reservado por el sistema.")
        if not EMAIL_LOCAL_PART_REGEX.match(val) or ".." in val:
            raise ValueError("Formato de alias inválido.")
        return val


class EmailConfigIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mailboxes: list[MailboxConfigIn] = Field(min_length=1)
    aliases: list[EmailAliasConfigIn] = Field(default_factory=list)


class MailboxConfigOut(BaseModel):
    local_part: str
    email_address: str
    display_name: str | None = None
    quota_mb: int
    has_password: bool


class EmailAliasConfigOut(BaseModel):
    source_local_part: str
    source_email: str
    destinations: list[str]


class EmailConfigOut(BaseModel):
    mailboxes: list[MailboxConfigOut]
    aliases: list[EmailAliasConfigOut]
    total_allocated_mb: int


class PlanLimitsOut(BaseModel):
    includes_hosting: bool
    includes_email: bool
    max_disk_mb: int
    max_mailboxes: int
    quota_per_mailbox_mb: int
    total_mail_quota_mb: int
    max_aliases: int
    hourly_send_limit: int
    daily_send_limit: int


class WizardStateOut(BaseModel):
    order_id: UUID
    order_ref: str
    order_status: OrderStatus
    subdomain_fqdn: str
    plan_name: str
    plan_limits: PlanLimitsOut
    site_mode: str
    static_site_ready: bool
    static_site_file_count: int | None = None
    current_step: str
    wp_config: WordPressConfigOut | None
    email_config: EmailConfigOut | None
    is_wordpress_ready: bool
    is_email_ready: bool
    can_confirm: bool
    confirmed_at: datetime | None
    provisioning_job_id: UUID | None = None


class WizardConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_installation: bool


class WizardCatalogOut(BaseModel):
    templates: list[dict[str, str]]
    categories: list[dict[str, str]]
