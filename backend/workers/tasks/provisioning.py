from uuid import UUID

from app.db.session import AsyncSessionLocal
from app.modules.provisioning.orchestrator import execute_provisioning_job
from app.modules.provisioning.providers import get_provisioning_providers
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(
    name="workers.tasks.provisioning.run_provisioning_job",
)
def run_provisioning_job(job_id: str) -> dict[str, str]:
    async def _run() -> dict[str, str]:
        providers = get_provisioning_providers()
        async with AsyncSessionLocal() as session:
            job = await execute_provisioning_job(
                session,
                job_id=UUID(job_id),
                providers=providers,
            )
            return {"job_id": str(job.id), "status": job.status.value}

    # The orchestrator persists the failing step and exposes a deliberate manual retry.
    # Replaying the whole saga automatically repeats external CyberPanel/DNS/mail actions
    # after permanent failures, delays useful diagnostics, and can race the admin retry.
    return run_async(_run())
