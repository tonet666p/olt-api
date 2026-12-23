"""Escrituras en la OLT: comprobar, aplicar, verificar, guardar y, si falla, revertir.

Todo es síncrono. Nunca se repite una escritura: si no se sabe cómo quedó la OLT, el
resultado es ``unknown`` y se relee el puerto para informar lo que muestra.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import SecretStr

from olt_api.drivers.base import (
    CommandError,
    OltDriver,
    OltError,
    OnuConfig,
    OnuProvision,
    OnuRemoval,
    OnuStatus,
    PonPort,
    WritePlan,
)
from olt_api.services.errors import JobError


class Session(Protocol):
    """Abre una sesión con la OLT, ejecuta la operación y la cierra."""

    def __call__[T](self, operation: Callable[[OltDriver], T], /) -> T: ...


@dataclass
class JobLog:
    """Lo que hizo un trabajo. Se llena sobre la marcha, para auditarlo aunque falle."""

    commands: list[str] = field(default_factory=list)
    # Vacío mientras no se envíe ningún comando de escritura.
    transcript: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    onu_id: int | None = None

    def record(self, command: str, output: str | None) -> None:
        if output is None:
            self.transcript.append({"command": command, "output": None})
        else:
            self.transcript[-1]["output"] = output


@dataclass(frozen=True)
class WriteResult:
    # Las del puerto tras el cambio, o ``None`` si no se pudieron releer.
    onus: list[OnuStatus] | None
    error: tuple[str, str] | None = None
    unknown: bool = False
    warnings: list[dict[str, Any]] = field(default_factory=list)


class _RejectedError(Exception):
    """La OLT respondió, pero el cambio no quedó como se pidió: hay que revertir."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


class _UncertainError(Exception):
    """Se perdió la OLT con la escritura empezada, o no se entendió la verificación."""


class _Change(Protocol):
    port: PonPort

    def check(self, driver: OltDriver) -> None:
        """Lanza ``JobError`` si la OLT no está como se suponía. No escribe."""
        ...

    def is_applied(self, driver: OltDriver, onus: list[OnuStatus]) -> bool: ...

    def undo(self, driver: OltDriver, log: JobLog) -> bool:
        """Deja la OLT como estaba y devuelve si lo consiguió."""
        ...

    def describe(self, onus: list[OnuStatus]) -> str:
        """Lo que se ve en el puerto cuando el resultado es incierto."""
        ...


def _find(onus: list[OnuStatus], serial_number: str, onu_id: int) -> OnuStatus | None:
    return next((o for o in onus if (o.serial_number, o.onu_id) == (serial_number, onu_id)), None)


class _Provision:
    def __init__(self, onu: OnuProvision, plan: WritePlan) -> None:
        self.port = onu.port
        self._onu = onu
        self._plan = plan

    def check(self, driver: OltDriver) -> None:
        onus = driver.read_onus(self.port)
        if any(onu.serial_number == self._onu.serial_number for onu in onus):
            raise JobError("onu_already_exists", "La ONU ya está registrada en la OLT.")
        if any(onu.onu_id == self._onu.onu_id for onu in onus):
            raise JobError(
                "onu_position_taken",
                f"Otra ONU ocupa la posición {self.port}/{self._onu.onu_id}. Sincroniza la OLT.",
            )
        detected = driver.read_unconfigured_onus()
        if not any(
            (onu.serial_number, onu.port) == (self._onu.serial_number, self.port)
            for onu in detected
        ):
            raise JobError(
                "onu_not_detected", f"La OLT ya no detecta la ONU en el puerto {self.port}."
            )

    def is_applied(self, driver: OltDriver, onus: list[OnuStatus]) -> bool:
        if self._find(onus) is None:
            return False
        configured = driver.read_service_ports(self.port, self._onu.onu_id)
        if self._onu.wan is not None:
            config = driver.read_onu_config(self.port, self._onu.onu_id)
            if config.wan != self._onu.wan:
                return False
        return sorted((s.vlan, s.gemport, s.user_vlan or 0) for s in configured) == sorted(
            (s.vlan, s.gemport, s.user_vlan) for s in self._onu.services
        )

    def undo(self, driver: OltDriver, log: JobLog) -> bool:
        # Si la posición la ocupa otra ONU, borrarla dejaría sin servicio a otro cliente.
        if self._find(driver.read_onus(self.port)) is None:
            return True
        driver.apply(self._plan.rollback or (), log.record)
        return self._find(driver.read_onus(self.port)) is None

    def describe(self, onus: list[OnuStatus]) -> str:
        if self._find(onus) is None:
            return "La OLT no muestra la ONU registrada."
        return "La OLT muestra la ONU registrada, pero su configuración puede estar incompleta."

    def _find(self, onus: list[OnuStatus]) -> OnuStatus | None:
        return _find(onus, self._onu.serial_number, self._onu.onu_id)


class _Removal:
    def __init__(self, onu: OnuRemoval, log: JobLog) -> None:
        self.port = onu.port
        self._onu = onu
        self._log = log
        self._before = OnuConfig(commands=(), service_ports={})

    def check(self, driver: OltDriver) -> None:
        if self._find(driver.read_onus(self.port)) is None:
            raise JobError(
                "onu_moved",
                f"La ONU ya no está en {self.port}/{self._onu.onu_id}. Sincroniza la OLT.",
            )
        # Sin copia completa de la configuración no se borra nada.
        self._before = driver.read_onu_config(self.port, self._onu.onu_id)
        self._log.details["previous_config"] = list(self._before.commands)
        if self._service_indexes(driver) != set(self._before.service_ports):
            raise JobError(
                "backup_incomplete", "No se pudo copiar toda la configuración de la ONU."
            )

    def is_applied(self, driver: OltDriver, onus: list[OnuStatus]) -> bool:
        return self._find(onus) is None

    def undo(self, driver: OltDriver, log: JobLog) -> bool:
        if self._find(driver.read_onus(self.port)) is None:
            return False
        current = self._service_indexes(driver)
        missing = [
            command for index, command in self._before.service_ports.items() if index not in current
        ]
        if missing:
            driver.apply(missing, log.record)
        return self._service_indexes(driver) == set(self._before.service_ports)

    def describe(self, onus: list[OnuStatus]) -> str:
        if self._find(onus) is None:
            return "La OLT ya no muestra la ONU."
        return "La OLT todavía muestra la ONU, pero pueden faltarle servicios."

    def _find(self, onus: list[OnuStatus]) -> OnuStatus | None:
        return _find(onus, self._onu.serial_number, self._onu.onu_id)

    def _service_indexes(self, driver: OltDriver) -> set[int]:
        return {s.index for s in driver.read_service_ports(self.port, self._onu.onu_id)}


def provision_onu(
    write: Session,
    read: Session,
    onu: OnuProvision,
    plan: WritePlan,
    log: JobLog,
    secret: SecretStr | None = None,
) -> WriteResult:
    return _run(write, read, _Provision(onu, plan), plan, log, secret)


def remove_onu(
    write: Session, read: Session, onu: OnuRemoval, plan: WritePlan, log: JobLog
) -> WriteResult:
    return _run(write, read, _Removal(onu, log), plan, log)


def _run(
    write: Session,
    read: Session,
    change: _Change,
    plan: WritePlan,
    log: JobLog,
    secret: SecretStr | None = None,
) -> WriteResult:
    try:
        return write(lambda driver: _attempt(driver, change, plan, log, secret))
    except _RejectedError as exc:
        # La sesión que falló pudo quedar dentro de un submodo: se abre otra.
        return _revert(write, read, change, exc, log)
    except _UncertainError as exc:
        return _uncertain(read, change, "olt_state_unknown", f"{exc} No se sabe si se aplicó todo.")


def _attempt(
    driver: OltDriver, change: _Change, plan: WritePlan, log: JobLog, secret: SecretStr | None
) -> WriteResult:
    change.check(driver)
    try:
        driver.apply(plan.commands, log.record, secret)
    except CommandError as exc:
        raise _RejectedError("olt_command_rejected", str(exc)) from exc
    except OltError as exc:
        raise _UncertainError(str(exc)) from exc
    try:
        onus = driver.read_onus(change.port)
        applied = change.is_applied(driver, onus)
    except OltError as exc:
        raise _UncertainError(str(exc)) from exc
    if not applied:
        raise _RejectedError("verification_failed", "La OLT no muestra el cambio pedido.")
    warnings = []
    try:
        driver.apply([plan.save], log.record)
    except OltError as exc:
        # El cambio funciona, pero se perdería si la OLT se reinicia.
        detail = f"El cambio está aplicado, pero no se confirmó que se guardara: {exc}"
        warnings = [{"target": "save", "code": "configuration_not_saved", "detail": detail}]
    return WriteResult(onus, warnings=warnings)


def _revert(
    write: Session, read: Session, change: _Change, cause: _RejectedError, log: JobLog
) -> WriteResult:
    def undo(driver: OltDriver) -> tuple[bool, list[OnuStatus]]:
        return change.undo(driver, log), driver.read_onus(change.port)

    log.details["rollback"] = "failed"
    try:
        reverted, onus = write(undo)
    except OltError as exc:
        return _uncertain(read, change, "rollback_failed", f"{cause} Al revertirlo: {exc}")
    if not reverted:
        return _uncertain(read, change, "rollback_failed", f"{cause} No se pudo revertir.")
    log.details["rollback"] = "succeeded"
    return WriteResult(onus, error=(cause.code, f"{cause} La OLT quedó como estaba."))


def _uncertain(read: Session, change: _Change, code: str, detail: str) -> WriteResult:
    try:
        onus = read(lambda driver: driver.read_onus(change.port))
    except OltError:
        return WriteResult(None, (code, f"{detail} Tampoco se pudo releer la OLT."), unknown=True)
    return WriteResult(onus, (code, f"{detail} {change.describe(onus)}"), unknown=True)
