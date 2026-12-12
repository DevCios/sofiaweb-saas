from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.enums import BillingCycle, ProvisioningJobStatus, ServiceStatus, SubscriptionStatus
from app.modules.wizard.schemas import validate_strong_password


class ProvisioningJobStepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_order: int
    step_name: str
    status: ProvisioningJobStatus
    attempts: int
    output_meta: dict | None
    error_detail: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ProvisioningJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    customer_id: UUID
    job_type: str
    status: ProvisioningJobStatus
    attempts: int
    max_attempts: int
    started_at: datetime | None
    finished_at: datetime | None
    error_summary: str | None
    steps: list[ProvisioningJobStepOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class HostingServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subdomain_id: UUID
    subdomain_fqdn: str
    status: ServiceStatus
    site_mode: str
    wp_admin_user: str | None
    wp_site_title: str | None
    wp_theme: str | None
    ssl_status: str
    disk_quota_mb: int
    disk_used_mb: int
    created_at: datetime


class MailboxOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    local_part: str
    email_address: str
    display_name: str | None
    quota_mb: int
    used_mb: int
    status: ServiceStatus
    mailu_synced_at: datetime | None


class EmailAliasOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_email: str
    destination_emails: list[str]
    is_active: bool


class EmailServiceOut(BaseModel):
    id: UUID
    subdomain_id: UUID
    domain_name: str
    status: ServiceStatus
    max_mailboxes: int
    quota_per_mailbox_mb: int
    total_quota_mb: int
    hourly_send_limit: int
    daily_send_limit: int
    reputation_status: str
    spf_verified: bool
    dkim_verified: bool
    dmarc_verified: bool
    mx_verified: bool = False
    # False when the customer keeps their own DNS and must add the mail records there.
    dns_managed: bool = True
    max_aliases: int = 0
    mailboxes: list[MailboxOut] = Field(default_factory=list)
    aliases: list[EmailAliasOut] = Field(default_factory=list)
    created_at: datetime


class SubscriptionSummaryOut(BaseModel):
    id: UUID
    order_id: UUID
    plan_code: str
    plan_name: str
    billing_cycle: BillingCycle
    price_pen: str
    subdomain_fqdn: str
    status: SubscriptionStatus
    current_period_start: datetime | None
    current_period_end: datetime | None
    auto_renew: bool
    created_at: datetime


class CustomerServicesOverviewOut(BaseModel):
    hosting_services: list[HostingServiceOut]
    email_services: list[EmailServiceOut]
    provisioning_jobs: list[ProvisioningJobOut]
    subscriptions: list[SubscriptionSummaryOut] = Field(default_factory=list)


class MailboxPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=10, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_strength(cls, v: str) -> str:
        return validate_strong_password(v, "La nueva contraseña del buzón")
