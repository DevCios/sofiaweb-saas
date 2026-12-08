from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, field_validator


class BrandingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_name: str = Field(min_length=2, max_length=80)
    tagline: str = Field(min_length=2, max_length=160)
    primary_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    accent_color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    support_email: EmailStr | None = None
    support_url: HttpUrl | None = None
    footer_text: str = Field(min_length=3, max_length=500)

    @field_validator("brand_name", "tagline", "footer_text")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Este campo no puede estar vacío.")
        return value


class BrandingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brand_name: str
    tagline: str
    primary_color: str
    accent_color: str
    support_email: str | None
    support_url: str | None
    footer_text: str
    logo_url: str
    updated_at: str
