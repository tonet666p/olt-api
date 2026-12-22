"""Protocolo que cumple cada driver, modelos de dominio y errores comunes.

Nada de aquí depende de una marca: los servicios trabajan solo con estos tipos.
"""

from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SerialNumber = Annotated[str, StringConstraints(pattern=r"^[0-9A-F]{16}$")]


class OltError(Exception):
    """Base de los errores al hablar con una OLT."""


class OltUnreachableError(OltError):
    """No se pudo conectar o la OLT dejó de responder. Una lectura puede reintentarse."""


class OltAuthenticationError(OltError):
    """La OLT rechazó las credenciales. No se reintenta: podría bloquear al usuario."""


class OltHostKeyError(OltError):
    """La clave SSH de la OLT no es conocida o cambió. No se reintenta."""


class OltSessionError(OltError):
    """La sesión no llegó al modo esperado."""


class CommandError(OltError):
    """La OLT respondió con un error a un comando."""

    def __init__(self, command: str, message: str) -> None:
        super().__init__(f"La OLT rechazó «{command}»: {message}")
        self.command = command
        self.message = message


class ParseError(OltError):
    """La salida no tiene el formato esperado. ``output`` la conserva para diagnosticar."""

    def __init__(self, reason: str, output: str) -> None:
        super().__init__(reason)
        self.output = output


class DomainModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class PonPort(DomainModel):
    frame: int = Field(default=0, ge=0)
    slot: int = Field(ge=0)
    port: int = Field(ge=0)

    def __str__(self) -> str:
        return f"{self.frame}/{self.slot}/{self.port}"


class OltVersion(DomainModel):
    product: str
    software_version: str
    patch: str | None
    uptime: timedelta | None


class Board(DomainModel):
    slot: int
    name: str
    status: str
    subtypes: tuple[str, ...] = ()
    online: bool | None = Field(description="None si la OLT no lo informa.")


class UnconfiguredOnu(DomainModel):
    port: PonPort
    serial_number: SerialNumber
    vendor_id: str | None
    model: str | None
    software_version: str | None
    detected_at: datetime | None


class OnuStatus(DomainModel):
    """Estado de una ONU autorizada.

    Las fechas vienen sin zona horaria: son la hora local de la OLT. La descripción
    puede venir cortada, y una ONU en línea puede no informar su potencia.
    """

    port: PonPort
    onu_id: int
    serial_number: SerialNumber
    run_state: Literal["online", "offline"]
    model: str | None
    description: str | None
    distance_m: int | None
    onu_rx_dbm: float | None
    onu_tx_dbm: float | None
    last_up_at: datetime | None
    last_down_at: datetime | None
    last_down_cause: str | None


class OnuSignal(DomainModel):
    """Medición óptica. ``olt_rx_dbm`` es la potencia de la ONU que recibe la OLT."""

    port: PonPort
    onu_id: int
    onu_rx_dbm: float | None
    onu_tx_dbm: float | None
    olt_rx_dbm: float | None
    temperature_c: float | None
    voltage_v: float | None
    bias_current_ma: float | None
    distance_m: int | None


class CliSession(Protocol):
    """Sesión abierta en modo privilegiado. Devuelve texto; no interpreta errores."""

    def run(self, command: str) -> str: ...

    def enter(self, context: str) -> str:
        """Entra en un submodo de configuración, por ejemplo el de una interfaz."""
        ...

    def leave(self) -> None:
        """Vuelve al modo privilegiado."""
        ...


class OltDriver(Protocol):
    """Operaciones de solo lectura. Cualquier error es un ``OltError``.

    Tras un ``CommandError`` o un ``ParseError`` la sesión sigue sirviendo, salvo en
    ``read_signals``, que puede quedar dentro de un submodo.
    """

    def read_version(self) -> OltVersion: ...

    def read_boards(self) -> list[Board]: ...

    def pon_ports(self, board: Board) -> list[PonPort] | None:
        """Puertos PON de una tarjeta, vacío si no tiene. ``None`` si el modelo es desconocido."""
        ...

    def read_unconfigured_onus(self) -> list[UnconfiguredOnu]: ...

    def read_onus(self, port: PonPort) -> list[OnuStatus]: ...

    def read_signals(self, port: PonPort) -> list[OnuSignal]: ...
