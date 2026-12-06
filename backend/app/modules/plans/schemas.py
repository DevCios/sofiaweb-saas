from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import BillingCycle, PlanType


class PlanFeatureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feature_key: str = Field(min_length=2, max_length=64)
    label: str = Field(min_length=2, max_length=140)
    value_int: int | None = Field(default=None, ge=0)
    value_str: str | None = Field(default=None, max_length=140)
    value_bool: bool | None = None
    sort_order: int = Field(default=0, ge=0)

    @field_validator("feature_key", "label")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("Debe contener al menos 2 caracteres no vacíos.")
        return normalized


class PlanFeatureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    feature_key: str
    label: str
    value_int: int | None
    value_str: str | None
    value_bool: bool | None
    sort_order: int


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Z0-9_-]+$")
    name: str = Field(min_length=2, max_length=120)
    tagline: str | None = Field(default=None, max_length=200)
    description: str | None = None
    plan_type: PlanType
    billing_cycle: BillingCycle = BillingCycle.MONTHLY
    price_pen: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    includes_hosting: bool = False
    includes_email: bool = False
    is_featured: bool = False
    is_active: bool = True
    sort_order: int = 0
    features: list[PlanFeatureIn] = Field(default_factory=list)


class PlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    tagline: str | None = Field(default=None, max_length=200)
    description: str | None = None
    plan_type: PlanType | None = None
    billing_cycle: BillingCycle | None = None
    price_pen: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    includes_hosting: bool | None = None
    includes_email: bool | None = None
    is_featured: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    features: list[PlanFeatureIn] | None = None


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    tagline: str | None
    description: str | None
    plan_type: PlanType
    billing_cycle: BillingCycle
    currency: str
    price_pen: Decimal
    includes_hosting: bool
    includes_email: bool
    is_featured: bool
    is_active: bool
    sort_order: int
    features: list[PlanFeatureOut]
    created_at: datetime
    updated_at: datetime
