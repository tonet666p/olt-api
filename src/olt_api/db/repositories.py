"""Consultas a la base. No confirman la transacción: eso lo decide el servicio."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Select, delete, func, insert, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.db.models import (
    WRITE_KINDS,
    AuditAction,
    AuditEvent,
    Job,
    JobKind,
    Olt,
    Onu,
    OnuSignalReading,
    RunState,
    UnconfiguredOnu,
    User,
)
from olt_api.drivers import base


async def _page[T](
    session: AsyncSession, query: Select[T], limit: int, offset: int
) -> tuple[Sequence[T], int]:
    total = await session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = (await session.scalars(query.limit(limit).offset(offset))).all()
    return items, total or 0


# OLTs


async def list_olts(session: AsyncSession, limit: int, offset: int) -> tuple[Sequence[Olt], int]:
    return await _page(session, select(Olt).order_by(Olt.name), limit, offset)


async def lock_olt(session: AsyncSession, olt_id: int) -> Olt | None:
    """Bloquea la fila: mientras tanto nadie puede crear trabajos para esa OLT."""
    return await session.scalar(select(Olt).where(Olt.id == olt_id).with_for_update())


# ONUs


async def list_onus(
    session: AsyncSession,
    *,
    olt_id: int | None,
    slot: int | None,
    port: int | None,
    run_state: RunState | None,
    search: str | None,
    limit: int,
    offset: int,
) -> tuple[Sequence[Onu], int]:
    query = select(Onu).order_by(Onu.olt_id, Onu.frame, Onu.slot, Onu.port, Onu.onu_id, Onu.id)
    if olt_id is not None:
        query = query.where(Onu.olt_id == olt_id)
    if slot is not None:
        query = query.where(Onu.slot == slot)
    if port is not None:
        query = query.where(Onu.port == port)
    if run_state is not None:
        query = query.where(Onu.run_state == run_state)
    if search:
        query = query.where(
            or_(
                Onu.serial_number.icontains(search, autoescape=True),
                Onu.description.icontains(search, autoescape=True),
            )
        )
    return await _page(session, query, limit, offset)


async def list_unconfigured_onus(
    session: AsyncSession, olt_id: int, limit: int, offset: int
) -> tuple[Sequence[UnconfiguredOnu], int]:
    query = (
        select(UnconfiguredOnu)
        .where(UnconfiguredOnu.olt_id == olt_id)
        .order_by(
            UnconfiguredOnu.frame,
            UnconfiguredOnu.slot,
            UnconfiguredOnu.port,
            UnconfiguredOnu.serial_number,
        )
    )
    return await _page(session, query, limit, offset)


async def save_onus(
    session: AsyncSession,
    olt_id: int,
    ports: Collection[base.PonPort],
    onus: Collection[base.OnuStatus],
    now: datetime,
) -> None:
    """Guarda lo leído en ``ports`` y borra las ONUs que ya no están en esos puertos.

    Los puertos que no se pudieron leer conservan sus ONUs con la fecha anterior.
    """
    # Si un serial apareciera en dos puertos, vale el registro que está en línea.
    by_serial = {
        onu.serial_number: onu for onu in sorted(onus, key=lambda onu: onu.run_state == "online")
    }
    if by_serial:
        statement = pg_insert(Onu)
        identity = {"id", "olt_id", "serial_number"}
        statement = statement.on_conflict_do_update(
            index_elements=["olt_id", "serial_number"],
            set_={
                column.name: statement.excluded[column.name]
                for column in Onu.__table__.columns
                if column.name not in identity
            },
        )
        await session.execute(
            statement,
            [
                {
                    "olt_id": olt_id,
                    "last_synced_at": now,
                    **onu.port.model_dump(),
                    **onu.model_dump(exclude={"port"}),
                }
                for onu in by_serial.values()
            ],
        )
    if ports:
        await session.execute(
            delete(Onu).where(
                Onu.olt_id == olt_id,
                tuple_(Onu.frame, Onu.slot, Onu.port).in_(
                    [(port.frame, port.slot, port.port) for port in ports]
                ),
                Onu.last_synced_at < now,
            )
        )


async def find_onu_by_serial(session: AsyncSession, olt_id: int, serial_number: str) -> Onu | None:
    query = select(Onu).where(Onu.olt_id == olt_id, Onu.serial_number == serial_number)
    return await session.scalar(query)


async def list_onu_positions(
    session: AsyncSession, olt_id: int, port: base.PonPort
) -> Collection[int]:
    """Números de ONU ocupados en un puerto."""
    query = select(Onu.onu_id).where(
        Onu.olt_id == olt_id,
        Onu.frame == port.frame,
        Onu.slot == port.slot,
        Onu.port == port.port,
    )
    return set((await session.scalars(query)).all())


async def forget_unconfigured_onu(session: AsyncSession, olt_id: int, serial_number: str) -> None:
    await session.execute(
        delete(UnconfiguredOnu).where(
            UnconfiguredOnu.olt_id == olt_id, UnconfiguredOnu.serial_number == serial_number
        )
    )


async def replace_unconfigured_onus(
    session: AsyncSession, olt_id: int, onus: Collection[base.UnconfiguredOnu], now: datetime
) -> None:
    await session.execute(delete(UnconfiguredOnu).where(UnconfiguredOnu.olt_id == olt_id))
    by_serial = {onu.serial_number: onu for onu in onus}
    if by_serial:
        await session.execute(
            insert(UnconfiguredOnu),
            [
                {
                    "olt_id": olt_id,
                    "last_synced_at": now,
                    **onu.port.model_dump(),
                    **onu.model_dump(exclude={"port"}),
                }
                for onu in by_serial.values()
            ],
        )


async def save_signals(
    session: AsyncSession,
    olt_id: int,
    signals: Mapping[str, base.OnuSignal],
    now: datetime,
) -> None:
    """Guarda las mediciones, indicadas por número de serie, de las ONUs conocidas."""
    ids = await session.execute(
        select(Onu.serial_number, Onu.id).where(
            Onu.olt_id == olt_id, Onu.serial_number.in_(signals)
        )
    )
    for serial_number, onu_pk in ids:
        values = signals[serial_number].model_dump(exclude={"port", "onu_id"})
        await session.merge(OnuSignalReading(id=onu_pk, last_synced_at=now, **values))


# Trabajos


async def create_job(
    session: AsyncSession, olt_id: int, kind: JobKind, onu_id: int | None
) -> Job | None:
    """Crea el trabajo, o devuelve ``None`` si ya hay uno igual en espera."""
    return await session.scalar(
        pg_insert(Job)
        .values(olt_id=olt_id, kind=kind, onu_id=onu_id)
        .on_conflict_do_nothing()
        .returning(Job)
    )


async def find_queued_job(
    session: AsyncSession, olt_id: int, kind: JobKind, onu_id: int | None
) -> Job | None:
    """Lo bloquea: no puede empezar ni terminar hasta que se confirme la transacción."""
    return await session.scalar(
        select(Job)
        .where(
            Job.olt_id == olt_id,
            Job.kind == kind,
            Job.onu_id.is_not_distinct_from(onu_id),
            Job.status == "queued",
        )
        .with_for_update()
    )


async def create_write_job(
    session: AsyncSession,
    *,
    olt_id: int,
    kind: JobKind,
    onu_id: int | None,
    requested_by: int | None,
    idempotency_key: str | None,
    request: dict[str, Any] | None,
    operation: dict[str, Any],
    plan: dict[str, Any],
    secret_encrypted: str | None = None,
) -> Job:
    job = Job(
        olt_id=olt_id,
        kind=kind,
        onu_id=onu_id,
        requested_by=requested_by,
        idempotency_key=idempotency_key,
        request=request,
        operation=operation,
        plan=plan,
        secret_encrypted=secret_encrypted,
    )
    session.add(job)
    await session.flush()
    await session.refresh(job)
    return job


async def find_job_by_key(session: AsyncSession, user_id: int | None, key: str) -> Job | None:
    return await session.scalar(
        select(Job).where(Job.requested_by == user_id, Job.idempotency_key == key)
    )


async def list_active_writes(session: AsyncSession, olt_id: int) -> Sequence[Job]:
    query = select(Job).where(
        Job.olt_id == olt_id, Job.kind.in_(WRITE_KINDS), Job.finished_at.is_(None)
    )
    return (await session.scalars(query)).all()


async def has_active_jobs(session: AsyncSession, olt_id: int) -> bool:
    query = select(Job.id).where(Job.olt_id == olt_id, Job.finished_at.is_(None)).limit(1)
    return await session.scalar(query) is not None


async def start_job(session: AsyncSession, job_id: int) -> Job | None:
    """Pasa el trabajo a ``running``, o devuelve ``None`` si ya no estaba en espera."""
    return await session.scalar(
        update(Job)
        .where(Job.id == job_id, Job.status == "queued")
        .values(status="running", started_at=func.now())
        .returning(Job)
    )


async def finish_job(
    session: AsyncSession,
    job_id: int,
    *,
    error: tuple[str, str] | None = None,
    warnings: Sequence[dict[str, Any]] = (),
    commands: Sequence[str] | None = None,
    unknown: bool = False,
    onu_id: int | None = None,
    transcript: Sequence[dict[str, Any]] | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Cierra el trabajo si sigue activo, y con él los eventos de auditoría que lo pidieron.

    ``error`` es el código y el detalle; con ``unknown``, no se sabe si la OLT aplicó el cambio.
    ``commands`` es nulo si no se sabe qué se envió. ``details`` se suma a los de la auditoría.
    """
    code, detail = error or (None, None)
    status: Literal["succeeded", "failed", "unknown"] = "failed" if error else "succeeded"
    if unknown:
        status = "unknown"
    await session.execute(
        update(AuditEvent)
        .where(AuditEvent.job_id == job_id, AuditEvent.result == "pending")
        .values(
            result=status,
            error_code=code,
            commands=None if commands is None else list(commands),
            transcript=None if transcript is None else list(transcript),
            details=AuditEvent.details.concat(details or {}),
            onu_id=func.coalesce(AuditEvent.onu_id, onu_id),
        )
    )
    await session.execute(
        update(Job)
        .where(Job.id == job_id, Job.finished_at.is_(None))
        .values(
            status=status,
            onu_id=func.coalesce(Job.onu_id, onu_id),
            error_code=code,
            error_detail=detail,
            secret_encrypted=None,
            warnings=list(warnings),
            finished_at=func.now(),
        )
    )


async def list_unqueued_jobs(session: AsyncSession, older_than: timedelta) -> Sequence[int]:
    """Trabajos que nunca llegaron a la cola porque la API se cortó a mitad de camino."""
    query = select(Job.id).where(
        Job.status == "queued",
        Job.queue_job_id.is_(None),
        Job.created_at < func.now() - older_than,
    )
    return (await session.scalars(query)).all()


# Usuarios


async def find_user(session: AsyncSession, username: str) -> User | None:
    return await session.scalar(select(User).where(User.username == username))


async def list_users(session: AsyncSession, limit: int, offset: int) -> tuple[Sequence[User], int]:
    return await _page(session, select(User).order_by(User.username), limit, offset)


async def lock_user(session: AsyncSession, user_id: int) -> User | None:
    query = select(User).where(User.id == user_id).with_for_update()
    return await session.scalar(query, execution_options={"populate_existing": True})


async def lock_active_admins(session: AsyncSession) -> Collection[int]:
    """Bloquea a los administradores activos: dos cambios a la vez no pueden dejar cero."""
    query = (
        select(User).where(User.role == "admin", User.is_active).order_by(User.id).with_for_update()
    )
    admins = await session.scalars(query, execution_options={"populate_existing": True})
    return {admin.id for admin in admins}


# Auditoría


async def list_audit_events(
    session: AsyncSession,
    *,
    user_id: int | None,
    olt_id: int | None,
    action: AuditAction | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
    offset: int,
) -> tuple[Sequence[AuditEvent], int]:
    query = select(AuditEvent).order_by(AuditEvent.id.desc())
    if user_id is not None:
        query = query.where(AuditEvent.user_id == user_id)
    if olt_id is not None:
        query = query.where(AuditEvent.olt_id == olt_id)
    if action is not None:
        query = query.where(AuditEvent.action == action)
    if since is not None:
        query = query.where(AuditEvent.created_at >= since)
    if until is not None:
        query = query.where(AuditEvent.created_at < until)
    return await _page(session, query, limit, offset)


async def failed_passwords(
    session: AsyncSession, username: str, source_ip: str | None, window: timedelta
) -> tuple[int, timedelta]:
    """Cuántas contraseñas fallidas hubo en ``window`` y cuánto falta para olvidar la primera."""
    query = select(func.count(), func.min(AuditEvent.created_at), func.now()).where(
        AuditEvent.username == username,
        AuditEvent.source_ip.is_not_distinct_from(source_ip),
        AuditEvent.result == "failed",
        AuditEvent.action.in_(["login", "password_change"]),
        AuditEvent.created_at > func.now() - window,
    )
    count, oldest, now = (await session.execute(query)).one()
    return count, oldest + window - now if oldest else timedelta()
