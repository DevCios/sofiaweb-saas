from app.db.session import AsyncSessionLocal
from app.integrations.pay_sofia import PaySofiaClient, get_pay_sofia_config
from app.modules.payments.service import sync_pending_payments_batch
from app.modules.subdomains.service import expire_stale_reservations
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(name="workers.tasks.payments.sync_pending_pay_sofia_orders")
def sync_pending_pay_sofia_orders() -> dict[str, int]:
    cfg = get_pay_sofia_config()
    if not cfg.is_configured:
        return {"checked": 0, "synced": 0, "errors": 0}

    async def _run() -> dict[str, int]:
        client = PaySofiaClient(config=cfg)
        async with AsyncSessionLocal() as session:
            return await sync_pending_payments_batch(
                session,
                pay_client=client,
                min_interval_seconds=120,
                batch_limit=25,
            )

    return run_async(_run())


@celery_app.task(name="workers.tasks.payments.expire_stale_subdomain_reservations")
def expire_stale_subdomain_reservations() -> dict[str, int]:
    async def _run() -> dict[str, int]:
        async with AsyncSessionLocal() as session:
            expired = await expire_stale_reservations(session)
            await session.commit()
            return {"expired_reservations": expired}

    return run_async(_run())
