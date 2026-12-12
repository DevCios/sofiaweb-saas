from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import OrderStatus, OrderType, SiteDomainMode
from app.modules.domains.contact import DomainContactIn


class OrderCreateRequest(BaseModel):
    """A plan order. Where the site lives depends on `domain_mode`:

    - GONPE_SUBDOMAIN: `reservation_token` of a reserved gon.pe subdomain.
    - REGISTER_DOMAIN: `domain` to buy with the plan, plus `registrant_contact`.
    - EXTERNAL_DOMAIN: `domain` the customer already owns elsewhere.
    - EXTERNAL_EMAIL: `domain` the customer owns, for an email-only plan; its DNS stays with them.
    """

    model_config = ConfigDict(extra="forbid")

    plan_id: UUID
    domain_mode: SiteDomainMode = SiteDomainMode.GONPE_SUBDOMAIN
    reservation_token: str | None = Field(default=None, min_length=10, max_length=128)
    domain: str | None = Field(default=None, min_length=3, max_length=253)
    registrant_contact: DomainContactIn | None = None
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _check_mode_fields(self) -> "OrderCreateRequest":
        if self.domain_mode == SiteDomainMode.GONPE_SUBDOMAIN:
            if not self.reservation_token:
                raise ValueError("Falta la reserva del subdominio (reservation_token).")
            if self.domain or self.registrant_contact:
                raise ValueError("Un pedido con subdominio no lleva dominio propio.")
        else:
            if not self.domain:
                raise ValueError("Indica el dominio del sitio.")
            if self.reservation_token:
                raise ValueError("Un pedido con dominio propio no lleva reserva de subdominio.")
            if self.domain_mode == SiteDomainMode.REGISTER_DOMAIN and self.registrant_contact is None:
                raise ValueError("Faltan los datos del titular del dominio.")
            if self.domain_mode != SiteDomainMode.REGISTER_DOMAIN and self.registrant_contact is not None:
                raise ValueError("Un dominio externo no lleva datos de titular.")
        return self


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
    domain_mode: SiteDomainMode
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
