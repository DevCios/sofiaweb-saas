from app.db.session import AsyncSessionLocal
from app.integrations.namecheap import NamecheapClient, get_namecheap_config
from app.modules.domains.service import process_domain_registrations
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(name="workers.tasks.domains.register_paid_domains")
def register_paid_domains() -> dict[str, int]:
    cfg = get_namecheap_config()
    if not cfg.is_configured:
        return {"checked": 0, "active": 0, "pending": 0, "failed": 0}

    async def _run() -> dict[str, int]:
        client = NamecheapClient(config=cfg)
        async with AsyncSessionLocal() as session:
            return await process_domain_registrations(session, client=client, batch_limit=10)

    return run_async(_run())
