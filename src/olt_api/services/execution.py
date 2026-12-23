"""Lo que hace el worker con cada trabajo: leer la OLT y guardar el resultado."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from olt_api.db import repositories
from olt_api.db.models import Job, JobKind, Olt, Onu
from olt_api.drivers.base import (
    CommandError,
    OltAuthenticationError,
    OltDriver,
    OltError,
    OltHostKeyError,
    OltSessionError,
    OltUnreachableError,
    OltVersion,
    OnuSignal,
    OnuStatus,
    ParseError,
    PonPort,
    UnconfiguredOnu,
)
from olt_api.services.errors import JobError

logger = logging.getLogger(__name__)

ERROR_CODES: dict[type[OltError], str] = {
    OltUnreachableError: "olt_unreachable",
    OltAuthenticationError: "olt_authentication_failed",
    OltHostKeyError: "olt_host_key_invalid",
    OltSessionError: "olt_session_error",
    CommandError: "olt_command_rejected",
    ParseError: "olt_output_unexpected",
}


class OltReader(Protocol):
    """Abre una sesión con la OLT y ejecuta la lectura. Es síncrono.

    Informa en ``on_command`` cada comando que envía.
    """

    def __call__[T](
        self, olt: Olt, operation: Callable[[OltDriver], T], on_command: Callable[[str], None], /
    ) -> T: ...


@dataclass(frozen=True)
class WorkerContext:
    sessions: async_sessionmaker[AsyncSession]
    read_olt: OltReader


type Warnings = list[dict[str, Any]]


@dataclass
class Snapshot:
    """Lo leído en una sincronización. ``onus`` solo tiene los puertos que respondieron."""

    version: OltVersion
    unconfigured: list[UnconfiguredOnu] | None = None
    onus: dict[PonPort, list[OnuStatus]] = field(default_factory=dict)
    warnings: Warnings = field(default_factory=list)

    def warn(self, target: str, code: str, detail: str) -> None:
        self.warnings.append({"target": target, "code": code, "detail": detail})


async def execute_job(context: WorkerContext, job_id: int) -> None:
    async with context.sessions() as session:
        job = await repositories.start_job(session, job_id)
        await session.commit()
        if job is None:
            return
        olt = await session.get_one(Olt, job.olt_id)
    log = {"job_id": job.id, "olt_id": olt.id}
    logger.info("Empieza %s", job.kind, extra=log)
    # Se llena mientras se envían, para que la auditoría los tenga aunque el trabajo falle.
    commands: list[str] = []
    try:
        warnings = await _HANDLERS[job.kind](context, olt, job, commands)
    except (OltError, JobError) as exc:
        code = exc.code if isinstance(exc, JobError) else ERROR_CODES[type(exc)]
        logger.warning("Falló %s: %s", job.kind, code, extra=log)
        await _finish(context, job_id, commands, error=(code, str(exc)))
    except Exception:
        await _finish(context, job_id, commands, error=("internal_error", "Error interno."))
        raise
    else:
        logger.info("Terminó %s con %d avisos", job.kind, len(warnings), extra=log)
        await _finish(context, job_id, commands, warnings=warnings)


async def _finish(
    context: WorkerContext,
    job_id: int,
    commands: list[str],
    *,
    error: tuple[str, str] | None = None,
    warnings: Warnings | None = None,
) -> None:
    async with context.sessions.begin() as session:
        await repositories.finish_job(
            session, job_id, error=error, warnings=warnings or [], commands=commands
        )


def read_snapshot(driver: OltDriver) -> Snapshot:
    """Lee toda la OLT en una sesión.

    Un puerto cuya respuesta no se entiende queda como aviso y no detiene el resto.
    Si no se pudo leer ninguno, falla.
    """
    snapshot = Snapshot(version=driver.read_version())
    ports: list[PonPort] = []
    for board in driver.read_boards():
        board_ports = driver.pon_ports(board)
        if board_ports is None:
            detail = f"No se sabe cuántos puertos PON tiene la tarjeta {board.name}."
            snapshot.warn(f"slot {board.slot}", "board_unknown", detail)
        else:
            ports += board_ports
    try:
        snapshot.unconfigured = driver.read_unconfigured_onus()
    except (CommandError, ParseError) as exc:
        snapshot.warn("unconfigured_onus", ERROR_CODES[type(exc)], str(exc))
    first_error: OltError | None = None
    for port in ports:
        try:
            snapshot.onus[port] = driver.read_onus(port)
        except (CommandError, ParseError) as exc:
            first_error = first_error or exc
            snapshot.warn(str(port), ERROR_CODES[type(exc)], str(exc))
    if first_error and not snapshot.onus:
        raise first_error
    return snapshot


async def _sync_olt(context: WorkerContext, olt: Olt, job: Job, commands: list[str]) -> Warnings:
    snapshot = await asyncio.to_thread(context.read_olt, olt, read_snapshot, commands.append)
    now = datetime.now(UTC)
    async with context.sessions.begin() as session:
        stored = await session.get_one(Olt, olt.id)
        stored.product = snapshot.version.product
        stored.software_version = snapshot.version.software_version
        stored.patch = snapshot.version.patch
        stored.last_synced_at = now
        if snapshot.unconfigured is not None:
            await repositories.replace_unconfigured_onus(
                session, olt.id, snapshot.unconfigured, now
            )
        onus = [onu for port_onus in snapshot.onus.values() for onu in port_onus]
        await repositories.save_onus(session, olt.id, snapshot.onus, onus, now)
    return snapshot.warnings


async def _measure_signal(
    context: WorkerContext, olt: Olt, job: Job, commands: list[str]
) -> Warnings:
    async with context.sessions() as session:
        onu = await session.get(Onu, job.onu_id)
    if onu is None:
        raise JobError("onu_not_found", "La ONU ya no existe.")
    port = PonPort(frame=onu.frame, slot=onu.slot, port=onu.port)
    serial_number = onu.serial_number

    def read(driver: OltDriver) -> Mapping[str, OnuSignal]:
        # La tabla de señal no trae seriales: se comprueba quién ocupa hoy cada posición.
        onus = {status.onu_id: status for status in driver.read_onus(port)}
        current = next((o for o in onus.values() if o.serial_number == serial_number), None)
        if current is None:
            raise JobError(
                "onu_moved", f"La ONU ya no está en el puerto {port}. Sincroniza la OLT."
            )
        if current.run_state == "offline":
            raise JobError("onu_offline", "La ONU está apagada o sin señal.")
        return {
            onus[signal.onu_id].serial_number: signal
            for signal in driver.read_signals(port)
            if signal.onu_id in onus
        }

    signals = await asyncio.to_thread(context.read_olt, olt, read, commands.append)
    async with context.sessions.begin() as session:
        await repositories.save_signals(session, olt.id, signals, datetime.now(UTC))
    if serial_number not in signals:
        raise JobError("signal_not_reported", "La OLT no informó la señal de la ONU.")
    return []


_HANDLERS: dict[JobKind, Callable[[WorkerContext, Olt, Job, list[str]], Awaitable[Warnings]]] = {
    "sync_olt": _sync_olt,
    "measure_signal": _measure_signal,
}
