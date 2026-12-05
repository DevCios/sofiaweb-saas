import asyncio
import logging
from uuid import UUID

logger = logging.getLogger("gonpe.provisioning.queue")


def _publish(job_id: str) -> None:
    # Imported lazily: workers import app modules.
    from workers.tasks.provisioning import run_provisioning_job

    # Fail fast instead of blocking the HTTP request while the broker is down.
    run_provisioning_job.apply_async(args=[job_id], retry=False, ignore_result=True)


async def enqueue_provisioning_job(job_id: UUID) -> bool:
    """Publishes a committed job to Celery.

    A broker failure never breaks the caller: the job stays QUEUED in the database
    and an admin can run it from /admin/provisioning-jobs/{id}/run.
    """
    try:
        await asyncio.to_thread(_publish, str(job_id))
    except Exception:
        logger.exception("No se pudo encolar el trabajo de aprovisionamiento %s", job_id)
        return False
    return True
