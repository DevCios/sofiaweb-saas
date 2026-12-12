from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.integrations.namecheap import NamecheapClient
from app.models.operations import ProvisioningJob
from app.modules.provisioning.providers import dns_client_configured, get_dns_client
from app.modules.provisioning.queue import enqueue_provisioning_job
from app.modules.site_domains.service import (
    process_pending_delegations,
    resolve_public_nameservers,
)
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(name="workers.tasks.site_domains.verify_site_domain_delegations")
def verify_site_domain_delegations() -> dict[str, int]:
    """Checks customer domains waiting to point at the platform nameservers and starts their setup."""
    dns = get_dns_client()
    if not dns_client_configured(dns):
        return {"checked": 0, "verified": 0, "dispatched": 0, "errors": 0}

    async def _dispatch(job: ProvisioningJob) -> None:
        if not settings.CELERY_AUTO_DISPATCH:
            return
        task_id = await enqueue_provisioning_job(job.id)
        if task_id:
            job.celery_task_id = task_id

    namecheap = NamecheapClient()

    async def _run() -> dict[str, int]:
        async with AsyncSessionLocal() as session:
            return await process_pending_delegations(
                session,
                powerdns=dns,
                resolver=resolve_public_nameservers,
                dispatch=_dispatch,
                # Domains bought here get their nameservers switched for the customer.
                namecheap=namecheap if namecheap.config.is_configured else None,
            )

    return run_async(_run())
