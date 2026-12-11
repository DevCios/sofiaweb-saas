from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import OrderStatus, OrderType


class OrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    reservation_token: str = Field(min_length=10, max_length=128)
    notes: str | None = Field(default=None, max_length=500)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    plan_id: UUID | None
    plan_code: str
    plan_name: str
    service_type: str
    quantity: int
    unit_price: Decimal
    total_price: Decimal
    plan_snapshot: dict


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_ref: str
    order_type: OrderType
    customer_id: UUID
    subdomain_fqdn: str
    status: OrderStatus
    currency: str
    subtotal_amount: Decimal
    total_amount: Decimal
    expires_at: datetime | None
    paid_at: datetime | None
    cancelled_at: datetime | None
    notes: str | None
    items: list[OrderItemOut]
    created_at: datetime
    updated_at: datetime


class AdminDashboardOut(BaseModel):
    total_customers: int
    active_plans: int
    total_orders: int
    pending_payment_orders: int
    active_subdomains: int
    active_reservations: int
    recent_audit_count: int
