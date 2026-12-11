from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.enums import DomainStatus
from app.modules.orders.schemas import OrderOut


class DomainCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str = Field(min_length=4, max_length=253)


class DomainQuoteOut(BaseModel):
    domain: str
    available: bool
    years: int = 1
    currency: str = "PEN"
    price_pen: Decimal | None = None
    reason: str | None = None


class DomainContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    organization: str | None = Field(default=None, max_length=200)
    address1: str = Field(min_length=3, max_length=200)
    address2: str | None = Field(default=None, max_length=200)
    city: str = Field(min_length=2, max_length=50)
    state_province: str = Field(min_length=2, max_length=50)
    postal_code: str = Field(min_length=2, max_length=20)
    country: str = Field(default="PE", pattern=r"^[A-Za-z]{2}$")
    # Namecheap format: +NNN.NNNNNNNNNN (e.g. +51.987654321)
    phone: str = Field(pattern=r"^\+\d{1,3}\.\d{4,14}$")
    email: EmailStr


class DomainOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: str = Field(min_length=4, max_length=253)
    contact: DomainContactIn


class DomainOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    domain_name: str
    status: DomainStatus
    years: int
    price_pen: Decimal
    order_id: UUID
    registered_at: datetime | None
    expires_at: datetime | None
    created_at: datetime


class DomainAdminOut(DomainOut):
    customer_id: UUID
    cost_usd: Decimal
    commission_rate: Decimal
    sale_price_usd: Decimal
    usd_to_pen_rate: Decimal
    charged_amount_usd: Decimal | None
    namecheap_domain_id: str | None
    namecheap_order_id: str | None
    registration_attempts: int
    last_attempt_at: datetime | None
    last_error: str | None


class DomainOrderOut(BaseModel):
    order: OrderOut
    domain: DomainOut
