from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "gonpe_workers",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=[
        "workers.tasks.payments",
        "workers.tasks.provisioning",
        "workers.tasks.operations",
        "workers.tasks.domains",
        "workers.tasks.site_domains",
        "workers.tasks.email_dns",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="America/Lima",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        # Conservative non-aggressive fallback sync alongside signed webhooks
        "sync-pending-pay-sofia-orders": {
            "task": "workers.tasks.payments.sync_pending_pay_sofia_orders",
            "schedule": 180.0,  # every 3 minutes
        },
        # Registers domains at Namecheap once PAY SOFIA confirmed the payment
        "register-paid-domains": {
            "task": "workers.tasks.domains.register_paid_domains",
            "schedule": 120.0,  # every 2 minutes
        },
        # Starts setup of customer domains once they point at the platform nameservers
        "verify-site-domain-delegations": {
            "task": "workers.tasks.site_domains.verify_site_domain_delegations",
            "schedule": 300.0,  # every 5 minutes
        },
        # Checks the mail records customers add to domains whose DNS they keep
        "verify-customer-email-dns": {
            "task": "workers.tasks.email_dns.verify_customer_email_dns",
            "schedule": 600.0,  # every 10 minutes
        },
        "expire-stale-subdomain-reservations": {
            "task": "workers.tasks.payments.expire_stale_subdomain_reservations",
            "schedule": 300.0,  # every 5 minutes
        },
        "check-vps2-dnsbl-reputation": {
            "task": "workers.tasks.operations.check_vps2_dnsbl_reputation",
            "schedule": 3600.0,  # hourly DNSBL reputation check
        },
        "mark-past-due-subscriptions": {
            "task": "workers.tasks.operations.mark_past_due_subscriptions",
            "schedule": 3600.0,  # hourly subscription expiry review
        },
    },
)
