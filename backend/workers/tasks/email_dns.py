from app.db.session import AsyncSessionLocal
from app.modules.email.service import process_customer_email_dns, resolve_public_records
from app.modules.provisioning.providers import get_dns_client
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(name="workers.tasks.email_dns.verify_customer_email_dns")
def verify_customer_email_dns() -> dict[str, int]:
    """Checks public DNS of email-only domains until their MX, SPF, DKIM and DMARC show up."""
    dns_config = get_dns_client().config

    async def _run() -> dict[str, int]:
        async with AsyncSessionLocal() as session:
            return await process_customer_email_dns(
                session, dns_config=dns_config, resolver=resolve_public_records
            )

    return run_async(_run())
