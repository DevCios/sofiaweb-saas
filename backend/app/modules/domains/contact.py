from pydantic import BaseModel, ConfigDict, EmailStr, Field


class DomainContactIn(BaseModel):
    """Registrant/admin/tech contact sent to Namecheap."""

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
