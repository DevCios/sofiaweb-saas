from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.wizard.schemas import MailboxConfigIn, validate_strong_password


class EmailDnsRecordOut(BaseModel):
    key: str
    record_type: str
    host: str
    name: str
    value: str
    priority: int | None = None
    verified: bool


class EmailDnsOut(BaseModel):
    email_service_id: UUID
    domain_name: str
    # True when the platform hosts the domain's DNS and wrote the records itself.
    managed: bool
    records: list[EmailDnsRecordOut]
    all_verified: bool
    dns_checked_at: datetime | None


class MailboxCreateRequest(MailboxConfigIn):
    """A new mailbox after the initial setup; here the password is required."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=10, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password(cls, v: str) -> str:  # type: ignore[override]
        return validate_strong_password(v, "La contraseña del buzón")
