from uuid import UUID

from app.core.enums import ProvisioningJobStatus
from app.db.session import AsyncSessionLocal
from app.modules.provisioning.orchestrator import execute_provisioning_job
from app.modules.provisioning.providers import get_provisioning_providers
from workers.celery_app import celery_app
from workers.runtime import run_async


@celery_app.task(
    bind=True,
    name="workers.tasks.provisioning.run_provisioning_job",
    max_retries=3,
    default_retry_delay=60,
)
def run_provisioning_job(self, job_id: str) -> dict[str, str]:
    async def _run() -> dict[str, str]:
        providers = get_provisioning_providers()
        async with AsyncSessionLocal() as session:
            job = await execute_provisioning_job(
                session,
                job_id=UUID(job_id),
                providers=providers,
            )
            return {"job_id": str(job.id), "status": job.status.value}

    result = run_async(_run())
    if result["status"] == ProvisioningJobStatus.FAILED.value and self.request.retries < self.max_retries:
        raise self.retry(countdown=60 * (self.request.retries + 1))
    return result
