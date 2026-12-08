from datetime import datetime
import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import WpComponentType, WpReleaseChannel, WpRolloutStatus

VERSION_REGEX = re.compile(r"^[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:-[a-zA-Z0-9._-]+)?$")
PLUGIN_SLUG_REGEX = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


class StageCoreReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=3, max_length=40)
    # Use the locale verified for the shared WordPress Core release on VPS 2.
    locale: str = Field(default="es_MX", pattern=r"^[a-z]{2}_[A-Z]{2}$")
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión inválida (ej. 6.8.1).")
        return val


class StagePluginReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    is_mandatory: bool = False
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        val = v.strip().lower()
        if not PLUGIN_SLUG_REGEX.match(val):
            raise ValueError("Slug de plugin inválido (usa minúsculas, números y guiones).")
        return val

    @field_validator("version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión de plugin inválida (ej. 6.5.2).")
        return val


class TriggerRolloutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_type: WpComponentType
    slug: str = Field(default="wordpress", min_length=2, max_length=64)
    target_version: str = Field(min_length=1, max_length=40)
    channel: WpReleaseChannel
    activate_on_tenants: bool = False

    @field_validator("slug")
    @classmethod
    def check_slug(cls, v: str) -> str:
        val = v.strip().lower()
        if not PLUGIN_SLUG_REGEX.match(val):
            raise ValueError("Slug inválido.")
        return val

    @field_validator("target_version")
    @classmethod
    def check_version(cls, v: str) -> str:
        val = v.strip()
        if not VERSION_REGEX.match(val):
            raise ValueError("Versión destino inválida.")
        return val


class UpdateTenantChannelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: WpReleaseChannel
    sync_now: bool = True


class WpReleaseArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    component_type: WpComponentType
    slug: str
    display_name: str
    version: str
    is_mandatory: bool
    is_active_canary: bool
    is_active_stable: bool
    status: str
    notes: str | None
    staged_at: datetime | None
    created_at: datetime


class WpRolloutJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    component_type: WpComponentType
    slug: str
    target_version: str
    previous_version: str | None
    channel: WpReleaseChannel
    status: WpRolloutStatus
    total_tenants: int
    succeeded_tenants: int
    failed_tenants: int
    details: dict | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class WpTenantOut(BaseModel):
    hosting_id: UUID
    subdomain_fqdn: str
    status: str
    wp_release_channel: str
    wp_core_version: str | None
    wp_shared_core: bool
    wp_theme: str | None


class WpComponentSummaryOut(BaseModel):
    component_type: WpComponentType
    slug: str
    display_name: str
    is_mandatory: bool
    canary_version: str | None
    stable_version: str | None
    available_versions: list[str]


class WpReleasesOverviewOut(BaseModel):
    core: WpComponentSummaryOut | None
    plugins: list[WpComponentSummaryOut]
    canary_tenants_count: int
    stable_tenants_count: int
    recent_rollouts: list[WpRolloutJobOut]
