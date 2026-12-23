"""Pedidos de alta y baja de ONUs. Prepara los comandos; los envía el worker."""

from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import CredentialCipher
from olt_api.db import repositories
from olt_api.db.models import Job, Olt, Onu, UnconfiguredOnu
from olt_api.drivers.base import OnuProvision, OnuRemoval, PonPort, WritePlan
from olt_api.drivers.planning import PLANNERS
from olt_api.schemas.onus import OnuCreate, PppoeWanCreate
from olt_api.services.audit import Actor
from olt_api.services.errors import ConflictError, InvalidRequestError, NotFoundError
from olt_api.services.jobs import JobQueue, enqueue, record_request
from olt_api.services.onus import get_onu

# Una rama GPON se divide como máximo entre 128 ONUs.
MAX_ONUS_PER_PORT = 128


async def preview_creation(session: AsyncSession, data: OnuCreate) -> WritePlan:
    olt = await _lock_writable_olt(session, data.olt_id)
    _, plan = await _plan_creation(session, olt, data)
    return plan


async def request_creation(
    session: AsyncSession,
    queue: JobQueue,
    cipher: CredentialCipher,
    actor: Actor,
    data: OnuCreate,
    idempotency_key: str | None,
) -> Job:
    """Encola el alta. Repetir la misma petición con la misma clave devuelve el mismo trabajo."""
    if idempotency_key is None:
        raise InvalidRequestError("idempotency_key_required", "Falta la cabecera Idempotency-Key.")
    # Pydantic oculta la contraseña al convertirla, así que ``request`` no la contiene.
    request = data.model_dump(mode="json")
    password = data.wan.password if isinstance(data.wan, PppoeWanCreate) else None
    if await repositories.lock_olt(session, data.olt_id) is None:
        raise _olt_not_found()
    if existing := await repositories.find_job_by_key(session, actor.user_id, idempotency_key):
        if existing.request != request:
            raise _key_reused()
        return existing
    olt = await _lock_writable_olt(session, data.olt_id)
    onu, plan = await _plan_creation(session, olt, data)
    try:
        job = await repositories.create_write_job(
            session,
            olt_id=olt.id,
            kind="create_onu",
            onu_id=None,
            requested_by=actor.user_id,
            idempotency_key=idempotency_key,
            request=request,
            operation=onu.model_dump(mode="json"),
            plan=plan.model_dump(mode="json"),
            secret_encrypted=cipher.encrypt(password) if password else None,
        )
    except IntegrityError as exc:
        # La misma clave llegó a la vez para otra OLT.
        raise _key_reused() from exc
    record_request(session, actor, job, _details(onu, plan))
    return await enqueue(session, queue, job)


async def preview_removal(session: AsyncSession, onu_id: int) -> WritePlan:
    onu = await get_onu(session, onu_id)
    olt = await _lock_writable_olt(session, onu.olt_id)
    _, plan = _plan_removal(olt, onu)
    return plan


async def request_removal(session: AsyncSession, queue: JobQueue, actor: Actor, onu_id: int) -> Job:
    """Encola la baja. Si ya hay una sin terminar para esa ONU, devuelve esa."""
    onu = await get_onu(session, onu_id)
    olt = await _lock_writable_olt(session, onu.olt_id)
    # Pudo moverse o desaparecer mientras se esperaba el bloqueo.
    current = await session.get(Onu, onu_id, populate_existing=True)
    if current is None:
        raise NotFoundError("onu_not_found", "La ONU no existe.")
    for job in await repositories.list_active_writes(session, olt.id):
        if job.kind == "delete_onu" and job.onu_id == current.id:
            return job
    removal, plan = _plan_removal(olt, current)
    job = await repositories.create_write_job(
        session,
        olt_id=olt.id,
        kind="delete_onu",
        onu_id=current.id,
        requested_by=actor.user_id,
        idempotency_key=None,
        request=None,
        operation=removal.model_dump(mode="json"),
        plan=plan.model_dump(mode="json"),
    )
    record_request(session, actor, job, _details(removal, plan))
    return await enqueue(session, queue, job)


async def _lock_writable_olt(session: AsyncSession, olt_id: int) -> Olt:
    """Con la fila bloqueada, dos pedidos a la vez no pueden elegir la misma posición."""
    olt = await repositories.lock_olt(session, olt_id)
    if olt is None:
        raise _olt_not_found()
    if not olt.write_enabled:
        raise ConflictError("write_disabled", "La OLT no tiene habilitada la escritura.")
    return olt


async def _plan_creation(
    session: AsyncSession, olt: Olt, data: OnuCreate
) -> tuple[OnuProvision, WritePlan]:
    serial_number = data.serial_number
    if await repositories.find_onu_by_serial(session, olt.id, serial_number):
        raise ConflictError("onu_already_exists", "La ONU ya está registrada en esa OLT.")
    detected = await session.get(UnconfiguredOnu, (olt.id, serial_number))
    if detected is None:
        raise ConflictError(
            "onu_not_detected", "La OLT no detectó esa ONU. Sincronízala y vuelve a intentarlo."
        )
    port = PonPort(frame=detected.frame, slot=detected.slot, port=detected.port)
    used = set(await repositories.list_onu_positions(session, olt.id, port))
    for job in await repositories.list_active_writes(session, olt.id):
        if job.kind != "create_onu":
            continue
        pending = OnuProvision.model_validate(job.operation)
        if pending.serial_number == serial_number:
            raise ConflictError("onu_write_in_progress", "Ya hay un alta en curso para esa ONU.")
        if pending.port == port:
            used.add(pending.onu_id)
    onu_id = next((i for i in range(MAX_ONUS_PER_PORT) if i not in used), None)
    if onu_id is None:
        raise ConflictError("pon_port_full", f"El puerto {port} no tiene posiciones libres.")
    onu = OnuProvision(
        port=port,
        onu_id=onu_id,
        serial_number=serial_number,
        description=data.description,
        line_profile_id=data.line_profile_id,
        service_profile_id=data.service_profile_id,
        services=tuple(service.to_domain() for service in data.services),
        wan=data.wan.to_domain(data.wan_vlan) if data.wan else None,
        lan_ports=data.wan.lan_ports if data.wan else 0,
    )
    return onu, PLANNERS[olt.platform].plan_provision(onu)


def _plan_removal(olt: Olt, onu: Onu) -> tuple[OnuRemoval, WritePlan]:
    removal = OnuRemoval(
        port=PonPort(frame=onu.frame, slot=onu.slot, port=onu.port),
        onu_id=onu.onu_id,
        serial_number=onu.serial_number,
    )
    return removal, PLANNERS[olt.platform].plan_removal(removal)


def _details(onu: OnuProvision | OnuRemoval, plan: WritePlan) -> dict[str, Any]:
    return {
        "serial_number": onu.serial_number,
        "position": f"{onu.port}/{onu.onu_id}",
        "plan": plan.model_dump(mode="json"),
    }


def _olt_not_found() -> NotFoundError:
    return NotFoundError("olt_not_found", "La OLT no existe.")


def _key_reused() -> ConflictError:
    return ConflictError("idempotency_key_reused", "Esa clave ya se usó para otra petición.")
