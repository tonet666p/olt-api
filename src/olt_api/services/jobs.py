"""Creación y consulta de trabajos."""

import logging
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.db import repositories
from olt_api.db.models import AuditAction, Job, JobKind
from olt_api.services import audit
from olt_api.services.audit import Actor
from olt_api.services.errors import NotFoundError, UnavailableError

_ACTIONS: dict[JobKind, AuditAction] = {
    "sync_olt": "olt_sync",
    "measure_signal": "signal_reading",
    "create_onu": "onu_create",
    "delete_onu": "onu_delete",
}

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
    session: AsyncSession,
    queue: JobQueue,
    actor: Actor,
    *,
    olt_id: int,
    kind: JobKind,
    onu_id: int | None = None,
) -> Job:
    """Encola un trabajo. Si ya hay uno igual en espera, devuelve ese."""
    if await repositories.lock_olt(session, olt_id) is None:
        raise NotFoundError("olt_not_found", "La OLT no existe.")
    job = await repositories.create_job(session, olt_id, kind, onu_id)
    while job is None:
        if existing := await repositories.find_queued_job(session, olt_id, kind, onu_id):
            record_request(session, actor, existing)
            await session.commit()
            return existing
        # El que esperaba empezó justo ahora: su lectura puede ser anterior a este pedido.
        job = await repositories.create_job(session, olt_id, kind, onu_id)
    record_request(session, actor, job)
    return await enqueue(session, queue, job)


async def enqueue(session: AsyncSession, queue: JobQueue, job: Job) -> Job:
    """Confirma la transacción y entrega el trabajo a la cola."""
    # Se confirma antes de encolar para que el worker encuentre la fila.
    await session.commit()
    try:
        job.queue_job_id = await queue.enqueue(job.id, job.olt_id)
    except Exception as exc:
        logger.exception("No se pudo encolar", extra={"job_id": job.id, "olt_id": job.olt_id})
        detail = "La cola de trabajos no está disponible."
        # No llegó a la OLT: la misma clave debe servir para volver a intentarlo.
        job.idempotency_key = None
        await repositories.finish_job(session, job.id, error=("queue_unavailable", detail))
        await session.commit()
        raise UnavailableError("queue_unavailable", detail) from exc
    await session.commit()
    await session.refresh(job)
    return job


def record_request(
    session: AsyncSession, actor: Actor, job: Job, details: dict[str, Any] | None = None
) -> None:
    """Queda pendiente: el resultado y los comandos se completan al terminar el trabajo."""
    audit.record(
        session,
        actor,
        _ACTIONS[job.kind],
        result="pending",
        olt_id=job.olt_id,
        onu_id=job.onu_id,
        job_id=job.id,
        details=details,
    )
