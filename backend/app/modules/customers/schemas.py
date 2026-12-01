from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.enums import CustomerStatus


class CustomerUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_name: str | None = Field(default=None, max_length=200)
    document_type: str | None = Field(default=None, max_length=20)
    document_number: str | None = Field(default=None, max_length=32)
    phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=400)


class AdminCustomerStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: CustomerStatus


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    customer_ref: str
    business_name: str | None
    document_type: str | None
    document_number: str | None
    phone: str | None
    address: str | None
    status: CustomerStatus
    created_at: datetime
    updated_at: datetime


class AdminCustomerOut(CustomerOut):
    email: EmailStr
    full_name: str
