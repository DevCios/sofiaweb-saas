from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

DECIMAL_AMOUNT_PATTERN = r"^[0-9]{1,10}\.[0-9]{2}$"


class PaySofiaOrderStatus(str, Enum):
    """Exact 6 statuses verified against PAY SOFIA v0.1.0 DB CHECK constraint."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    DISPUTED = "disputed"


class PaySofiaRefundStatus(str, Enum):
    """Exact 3 statuses verified against PAY SOFIA v0.1.0 RefundOut."""

    REQUESTED = "requested"
    APPROVED = "approved"
    REJECTED = "rejected"


class PaymentOrderCreate(BaseModel):
    """Strict mirror of OpenAPI 3.1.0 PaymentOrderCreate (additionalProperties: false)."""

    model_config = ConfigDict(extra="forbid")

    consumer_order_ref: str = Field(min_length=1, max_length=64)
    product_code: str = Field(min_length=1, max_length=40)
    organization_ref: str = Field(min_length=1, max_length=64)
    customer_ref: str | None = Field(default=None, max_length=64)
    payer_email: EmailStr | None = None
    concept: str = Field(min_length=1, max_length=120)
    currency: Literal["PEN"] = "PEN"
    amount: str = Field(pattern=DECIMAL_AMOUNT_PATTERN)
    return_url: str = Field(min_length=1, max_length=500)
    expires_in_minutes: int = Field(default=1440, ge=15, le=4320)
    correlation_id: str | None = Field(default=None, max_length=64)


class TransactionOut(BaseModel):
    """Mirror of OpenAPI 3.1.0 TransactionOut."""

    model_config = ConfigDict(extra="ignore")

    id: str
    provider_payment_id: str
    status: PaySofiaOrderStatus
    status_detail: str | None = None
    amount: str
    amount_refunded: str
    fee_amount: str | None = None
    net_amount: str | None = None
    payment_method: str | None = None
    approved_at: datetime | None = None


class PaymentOrderOut(BaseModel):
    """Mirror of OpenAPI 3.1.0 PaymentOrderOut."""

    model_config = ConfigDict(extra="ignore")

    id: str
    status: PaySofiaOrderStatus
    consumer_order_ref: str
    product_code: str
    organization_ref: str
    concept: str
    currency: str
    amount: str
    amount_refunded: str
    checkout_url: str | None = None
    expires_at: datetime
    provider: str = "mercadopago"
    transactions: list[TransactionOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class RefundCreate(BaseModel):
    """Strict mirror of OpenAPI 3.1.0 RefundCreate (additionalProperties: false)."""

    model_config = ConfigDict(extra="forbid")

    amount: str | None = Field(default=None, pattern=DECIMAL_AMOUNT_PATTERN)
    reason: str = Field(min_length=3, max_length=200)


class RefundOut(BaseModel):
    """Mirror of OpenAPI 3.1.0 RefundOut."""

    model_config = ConfigDict(extra="ignore")

    id: str
    payment_order_id: str
    amount: str
    status: PaySofiaRefundStatus
    created_at: datetime
