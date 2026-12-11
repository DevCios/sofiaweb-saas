from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import OrderStatus, OrderType
from app.integrations.pay_sofia.schemas import (
    DECIMAL_AMOUNT_PATTERN,
    PaySofiaRefundStatus,
)


class PaymentTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pay_sofia_tx_id: str
    provider_payment_id: str
    status: str
    status_detail: str | None
    amount: Decimal
    amount_refunded: Decimal
    fee_amount: Decimal | None
    net_amount: Decimal | None
    payment_method: str | None
    approved_at: datetime | None


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    pay_sofia_order_id: str | None
    consumer_order_ref: str
    organization_ref: str
    product_code: str
    provider: str
    provider_status: str
    currency: str
    amount: Decimal
    amount_refunded: Decimal
    checkout_url: str | None
    expires_at: datetime | None
    last_synced_at: datetime | None
    transactions: list[PaymentTransactionOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class OrderPaymentStatusOut(BaseModel):
    order_id: UUID
    order_ref: str
    order_type: OrderType = OrderType.PLAN
    order_status: OrderStatus
    subdomain_fqdn: str
    wizard_enabled: bool
    can_retry: bool
    payment: PaymentOut | None


class AdminRefundRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: str | None = Field(default=None, pattern=DECIMAL_AMOUNT_PATTERN)
    reason: str = Field(min_length=3, max_length=200)


class AdminRefundResponse(BaseModel):
    refund_id: str
    payment_order_id: str
    amount: str
    status: PaySofiaRefundStatus
    created_at: datetime
    payment: PaymentOut
    order_status: OrderStatus


class WebhookAckResponse(BaseModel):
    received: bool
    verified: bool
    payment_order_id: str | None = None
    order_status: OrderStatus | None = None
