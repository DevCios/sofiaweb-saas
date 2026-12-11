from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import ReservationStatus, SiteDomainMode, SubdomainStatus


class SubdomainCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subdomain: str = Field(min_length=1, max_length=120)


class SubdomainCheckResponse(BaseModel):
    available: bool
    label: str
    fqdn: str
    reason: str | None = None


class SubdomainReserveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subdomain: str = Field(min_length=1, max_length=120)


class SubdomainReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    fqdn: str
    reservation_token: str
    status: ReservationStatus
    expires_at: datetime
    created_at: datetime


class SubdomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str | None  # NULL for full domains (minegocio.com)
    fqdn: str
    domain_mode: SiteDomainMode
    customer_id: UUID | None
    status: SubdomainStatus
    delegation_verified_at: datetime | None
    delegation_checked_at: datetime | None
    delegation_last_result: str | None
    created_at: datetime
    updated_at: datetime


class MySubdomainsResponse(BaseModel):
    subdomains: list[SubdomainOut]
    active_reservations: list[SubdomainReservationOut]


class ReservedSubdomainCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=2, max_length=63)
    reason: str = Field(default="RESERVED", max_length=100)
    notes: str | None = None


class ReservedSubdomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    reason: str
    notes: str | None
    created_at: datetime
