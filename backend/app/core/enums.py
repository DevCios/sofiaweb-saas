from enum import Enum


class UserRole(str, Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    ADMIN = "ADMIN"
    SUPPORT = "SUPPORT"
    CUSTOMER = "CUSTOMER"


class CustomerStatus(str, Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    CLOSED = "CLOSED"


class PlanType(str, Enum):
    HOSTING = "HOSTING"
    EMAIL = "EMAIL"
    BUNDLE = "BUNDLE"


class BillingCycle(str, Enum):
    MONTHLY = "MONTHLY"
    QUARTERLY = "QUARTERLY"
    SEMIANNUAL = "SEMIANNUAL"
    ANNUAL = "ANNUAL"


class OrderStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"
    CONFIGURING = "CONFIGURING"
    PROVISIONING = "PROVISIONING"
    ACTIVE = "ACTIVE"
    PROVISIONING_FAILED = "PROVISIONING_FAILED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"


class OrderType(str, Enum):
    PLAN = "PLAN"
    DOMAIN = "DOMAIN"


class SiteDomainMode(str, Enum):
    """Where a plan's website and email live."""

    GONPE_SUBDOMAIN = "GONPE_SUBDOMAIN"  # minegocio.gon.pe
    REGISTER_DOMAIN = "REGISTER_DOMAIN"  # new domain bought in the same order
    EXTERNAL_DOMAIN = "EXTERNAL_DOMAIN"  # customer's own domain, delegated to our nameservers
    # Customer's own domain for email only: their DNS stays where it is and they
    # add our mail records (MX, SPF, DKIM, DMARC) there. Max 15 chars (column size).
    EXTERNAL_EMAIL = "EXTERNAL_EMAIL"


# Full domains whose whole DNS zone the platform hosts (delegated to our nameservers).
DELEGATED_DOMAIN_MODES = frozenset({SiteDomainMode.REGISTER_DOMAIN, SiteDomainMode.EXTERNAL_DOMAIN})


class DomainStatus(str, Enum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    PAID = "PAID"  # paid, waiting for the registration worker
    REGISTERING = "REGISTERING"  # sent to Namecheap; confirm with getInfo before retrying
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"  # needs admin review / refund
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class SubscriptionStatus(str, Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    SUSPENDED = "SUSPENDED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class SubdomainStatus(str, Enum):
    RESERVED = "RESERVED"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    RELEASED = "RELEASED"


class ReservationStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CONVERTED = "CONVERTED"
    EXPIRED = "EXPIRED"
    RELEASED = "RELEASED"


class ServiceStatus(str, Enum):
    PENDING = "PENDING"
    PROVISIONING = "PROVISIONING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    FAILED = "FAILED"
    TERMINATED = "TERMINATED"


class ProvisioningJobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ServerRole(str, Enum):
    APP = "APP"
    HOSTING = "HOSTING"
    MAIL = "MAIL"
    DNS = "DNS"


class DnsRecordType(str, Enum):
    A = "A"
    AAAA = "AAAA"
    MX = "MX"
    TXT = "TXT"
    CNAME = "CNAME"


class BackupTargetType(str, Enum):
    PLATFORM_DB = "PLATFORM_DB"
    WP_SITE = "WP_SITE"
    MAILU = "MAILU"


class WpComponentType(str, Enum):
    CORE = "CORE"
    PLUGIN = "PLUGIN"
    MU_PLUGIN = "MU_PLUGIN"


class WpReleaseChannel(str, Enum):
    CANARY = "canary"
    STABLE = "stable"


class WpRolloutStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"


# Valid state transitions for Orders (Commercial State Machine)
ORDER_ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.DRAFT: {OrderStatus.PENDING_PAYMENT, OrderStatus.CANCELLED},
    OrderStatus.PENDING_PAYMENT: {OrderStatus.PAID, OrderStatus.CANCELLED},
    # PAID -> PROVISIONING is used by domain orders, which have no wizard step.
    OrderStatus.PAID: {OrderStatus.CONFIGURING, OrderStatus.PROVISIONING, OrderStatus.REFUNDED},
    OrderStatus.CONFIGURING: {OrderStatus.PROVISIONING, OrderStatus.REFUNDED},
    OrderStatus.PROVISIONING: {OrderStatus.ACTIVE, OrderStatus.PROVISIONING_FAILED},
    OrderStatus.PROVISIONING_FAILED: {OrderStatus.PROVISIONING, OrderStatus.REFUNDED},
    OrderStatus.ACTIVE: {OrderStatus.REFUNDED},
    OrderStatus.CANCELLED: set(),
    OrderStatus.REFUNDED: set(),
}
