"""Creación y consulta de trabajos."""

import logging
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.db import repositories
from olt_api.db.models import Job, JobKind
from olt_api.services.errors import NotFoundError, UnavailableError

logger = logging.getLogger(__name__)


class JobQueue(Protocol):
    async def enqueue(self, job_id: int, olt_id: int) -> int:
        """Encola el trabajo y devuelve su número en la cola."""
        ...


async def get_job(session: AsyncSession, job_id: int) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("job_not_found", "El trabajo no existe.")
    return job


async def request_job(
    session: AsyncSession, queue: JobQueue, *, olt_id: int, kind: JobKind, onu_id: int | None = None
) -> Job:
    """Encola un trabajo. Si ya hay uno igual en espera, devuelve ese."""
    if await repositories.lock_olt(session, olt_id) is None:
        raise NotFoundError("olt_not_found", "La OLT no existe.")
    job = await repositories.create_job(session, olt_id, kind, onu_id)
    while job is None:
        if existing := await repositories.find_queued_job(session, olt_id, kind, onu_id):
            return existing
        # El que esperaba empezó justo ahora: su lectura puede ser anterior a este pedido.
        job = await repositories.create_job(session, olt_id, kind, onu_id)
    # Se confirma antes de encolar para que el worker encuentre la fila.
    await session.commit()
    try:
        job.queue_job_id = await queue.enqueue(job.id, olt_id)
    except Exception as exc:
        logger.exception("No se pudo encolar", extra={"job_id": job.id, "olt_id": olt_id})
        detail = "La cola de trabajos no está disponible."
        await repositories.finish_job(session, job.id, error=("queue_unavailable", detail))
        await session.commit()
        raise UnavailableError("queue_unavailable", detail) from exc
    await session.commit()
    await session.refresh(job)
    return job
