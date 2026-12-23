"""Tareas que ejecuta el worker."""

import logging
from datetime import timedelta

from procrastinate import App, JobContext
from procrastinate.jobs import Status

from olt_api.db import repositories
from olt_api.db.models import WRITE_KINDS, Job
from olt_api.jobs.queue import RUN_JOB
from olt_api.services.execution import WorkerContext, execute_job

logger = logging.getLogger(__name__)

CLOSE_LOST_JOBS = "olt_api:close_lost_jobs"
# Clave de ``additional_context`` donde el worker deja sus dependencias.
CONTEXT_KEY = "worker_context"


def register_tasks(app: App) -> None:
    app.task(name=RUN_JOB, pass_context=True)(run_job)
    close = app.task(name=CLOSE_LOST_JOBS, pass_context=True, queueing_lock=CLOSE_LOST_JOBS)
    app.periodic(cron="* * * * *")(close(close_lost_jobs))


async def run_job(context: JobContext, job_id: int) -> None:
    await execute_job(context.additional_context[CONTEXT_KEY], job_id)


async def close_lost_jobs(context: JobContext, timestamp: int) -> None:
    await fail_lost_jobs(context.app, context.additional_context[CONTEXT_KEY])


async def fail_lost_jobs(app: App, context: WorkerContext) -> None:
    """Cierra los trabajos que quedaron a medias y libera el bloqueo de su OLT.

    Pasa cuando el worker o la API se cortan de golpe. Una escritura que ya había
    empezado queda ``unknown``: no se sabe qué alcanzó a aplicar la OLT.
    """
    for lost in await app.job_manager.get_stalled_jobs(task_name=RUN_JOB):
        job_id = int(str(lost.task_kwargs["job_id"]))
        logger.warning("El worker se detuvo a mitad del trabajo", extra={"job_id": job_id})
        async with context.sessions.begin() as session:
            job = await session.get(Job, job_id)
            unknown = job is not None and job.kind in WRITE_KINDS and job.status == "running"
            detail = "El worker se detuvo antes de terminar."
            if unknown:
                detail += " Sincroniza la OLT para ver si el cambio se aplicó."
            await repositories.finish_job(
                session, job_id, error=("worker_lost", detail), unknown=unknown
            )
        await app.job_manager.finish_job(lost, status=Status.FAILED, delete_job=True)
    async with context.sessions.begin() as session:
        for job_id in await repositories.list_unqueued_jobs(session, timedelta(minutes=2)):
            detail = "El trabajo no llegó a la cola."
            await repositories.finish_job(session, job_id, error=("queue_unavailable", detail))
