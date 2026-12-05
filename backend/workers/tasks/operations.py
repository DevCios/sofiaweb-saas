from sqlalchemy import select

from app.core.enums import SubscriptionStatus
from app.db.base import utc_now
from app.db.session import AsyncSessionLocal
from app.models.order import Subscription
from app.models.service import Server
from app.modules.operations.dnsbl import check_ip_dnsbl
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(name="workers.tasks.operations.check_vps2_dnsbl_reputation")
def check_vps2_dnsbl_reputation() -> dict[str, object]:
    """Scheduled DNSBL check for VPS 2 primary and dedicated outbound mail IP."""

    async def _run() -> dict[str, object]:
        async with AsyncSessionLocal() as session:
            srv = (
                await session.execute(select(Server).where(Server.code == "VPS2_HOSTING"))
            ).scalar_one_or_none()
            if not srv or srv.public_ipv4 in ("0.0.0.0", "127.0.0.1"):
                return {"skipped": True}

            target_ip = srv.mail_outbound_ipv4 or srv.public_ipv4
            result = await check_ip_dnsbl(target_ip)
            meta = dict(srv.capacity_meta or {})
            meta["dnsbl_listed"] = result["listed_on"]
            srv.capacity_meta = meta
            if not result["clean"]:
                srv.health_status = "CRITICAL"
            await session.commit()
            return result

    return run_async(_run())


@celery_app.task(name="workers.tasks.operations.mark_past_due_subscriptions")
def mark_past_due_subscriptions() -> dict[str, int]:
    """Marks expired subscriptions as PAST_DUE without deleting customer data."""

    async def _run() -> dict[str, int]:
        now = utc_now()
        async with AsyncSessionLocal() as session:
            rows = (
                await session.execute(
                    select(Subscription).where(
                        Subscription.status == SubscriptionStatus.ACTIVE,
                        Subscription.current_period_end.is_not(None),
                        Subscription.current_period_end < now,
                    )
                )
            ).scalars().all()
            for sub in rows:
                sub.status = SubscriptionStatus.PAST_DUE
            await session.commit()
            return {"marked_past_due": len(rows)}

    return run_async(_run())


@celery_app.task(name="workers.tasks.operations.run_wordpress_rollout")
def run_wordpress_rollout(
    component_type: str,
    slug: str,
    target_version: str,
    channel: str,
    activate_on_tenants: bool = False,
) -> dict[str, object]:
    """Asynchronous Celery task for centralized WordPress Core or Base Plugin rollout."""
    from app.core.enums import WpComponentType, WpReleaseChannel
    from app.integrations.wordpress import WordPressClient
    from app.modules.wordpress_releases.service import execute_rollout

    async def _run() -> dict[str, object]:
        async with AsyncSessionLocal() as session:
            job = await execute_rollout(
                session,
                wp_client=WordPressClient(),
                component_type=WpComponentType(component_type),
                slug=slug,
                target_version=target_version,
                channel=WpReleaseChannel(channel),
                activate_on_tenants=activate_on_tenants,
            )
            return {
                "rollout_id": str(job.id),
                "status": job.status.value,
                "succeeded_tenants": job.succeeded_tenants,
                "failed_tenants": job.failed_tenants,
            }

    return run_async(_run())
