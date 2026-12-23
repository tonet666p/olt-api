"""Protocolo que cumple cada driver, modelos de dominio y errores comunes.

Nada de aquí depende de una marca: los servicios trabajan solo con estos tipos.
"""

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

SerialNumber = Annotated[str, StringConstraints(pattern=r"^[0-9A-F]{16}$")]
# Lista blanca: comillas, «?», saltos de línea y caracteres de control permitirían
# inyectar comandos. Los acentos quedan fuera porque la OLT no los garantiza.
Description = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9 _.,/()+:-]+$")
]
ProfileId = Annotated[int, Field(ge=0, le=8192)]
VlanId = Annotated[int, Field(ge=1, le=4093)]
PppoeUsername = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._@+-]+$")
]
# ASCII visible, sin espacios ni comillas, «?» ni barra invertida.
PPPOE_PASSWORD_PATTERN = r"^[!#-&(->@-\[\]-~]+$"  # noqa: S105
# Ocupa el lugar de la contraseña en todo lo que se guarda o se muestra. Ningún texto libre
# admite asteriscos, así que no puede aparecer por otro motivo.
SECRET_PLACEHOLDER = "******"  # noqa: S105
TrafficTable = Annotated[int, Field(ge=0, le=1023)]

# Recibe cada comando de escritura antes de enviarlo, con ``None``, y luego con su respuesta.
type WriteRecorder = Callable[[str, str | None], None]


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


class OnuService(DomainModel):
    """Una VLAN que se entrega a la ONU."""

    vlan: VlanId
    user_vlan: VlanId
    gemport: int = Field(ge=0, le=1023)
    upstream_traffic_table: TrafficTable | None = None
    downstream_traffic_table: TrafficTable | None = None


class PppoeWan(DomainModel):
    """La ONU se conecta con usuario. La contraseña viaja aparte: esto se guarda y se audita."""

    mode: Literal["pppoe"] = "pppoe"
    vlan: VlanId
    username: PppoeUsername


class DhcpWan(DomainModel):
    """La ONU recibe su IP por DHCP (IPoE)."""

    mode: Literal["dhcp"] = "dhcp"
    vlan: VlanId


type OnuWan = Annotated[PppoeWan | DhcpWan, Field(discriminator="mode")]


class OnuProvision(DomainModel):
    """Alta de una ONU en una posición libre."""

    port: PonPort
    onu_id: int = Field(ge=0, le=127)
    serial_number: SerialNumber
    description: Description
    line_profile_id: ProfileId
    service_profile_id: ProfileId
    services: tuple[OnuService, ...] = Field(min_length=1, max_length=8)
    # Nulo si la ONU solo hace de puente o se configura por otro medio.
    wan: OnuWan | None = None
    lan_ports: int = Field(default=0, ge=0, le=8)


class OnuRemoval(DomainModel):
    port: PonPort
    onu_id: int = Field(ge=0)
    serial_number: SerialNumber


class WritePlan(DomainModel):
    """Lo que se enviará a la OLT, en orden. ``save`` va aparte: solo tras verificar."""

    commands: tuple[str, ...]
    save: str
    rollback: tuple[str, ...] | None = Field(
        description="None si depende de lo que la OLT tenga configurado al ejecutar."
    )


class ServicePort(DomainModel):
    """Servicio configurado en la OLT para una ONU."""

    index: int
    vlan: int
    gemport: int
    user_vlan: int | None = Field(description="None si no se distingue por VLAN.")


class OnuConfig(DomainModel):
    """Configuración actual de una ONU, como los comandos que la crean, sin contraseñas."""

    commands: tuple[str, ...]
    # Por índice, para reponer solo los que falten.
    service_ports: dict[int, str]
    wan: PppoeWan | DhcpWan | None = None


class CliSession(Protocol):
    """Sesión abierta en modo privilegiado. Devuelve texto; no interpreta errores."""

    def run(self, command: str) -> str: ...

    def enter(self, context: str) -> str:
        """Entra en un submodo de configuración, por ejemplo el de una interfaz."""
        ...

    def configure(self, command: str, secret: SecretStr | None = None) -> str:
        """Envía un comando en modo de configuración, sin salir del submodo actual.

        ``secret`` reemplaza a ``SECRET_PLACEHOLDER`` solo al enviarlo, no en los registros.

        Si la OLT pide confirmación, devuelve la pregunta y queda esperando.
        """
        ...

    def confirm(self) -> str:
        """Responde que sí a la pregunta que dejó ``configure``."""
        ...

    def leave(self) -> None:
        """Vuelve al modo privilegiado."""
        ...


class OltDriver(Protocol):
    """Operaciones sobre una OLT. Cualquier error es un ``OltError``.

    Tras un ``CommandError`` o un ``ParseError`` la sesión sigue sirviendo, salvo en
    ``read_signals`` y ``apply``, que pueden quedar dentro de un submodo.
    """

    def read_version(self) -> OltVersion: ...

    def read_boards(self) -> list[Board]: ...

    def pon_ports(self, board: Board) -> list[PonPort] | None:
        """Puertos PON de una tarjeta, vacío si no tiene. ``None`` si el modelo es desconocido."""
        ...

    def read_unconfigured_onus(self) -> list[UnconfiguredOnu]: ...

    def read_onus(self, port: PonPort) -> list[OnuStatus]: ...

    def read_signals(self, port: PonPort) -> list[OnuSignal]: ...

    def read_service_ports(self, port: PonPort, onu_id: int) -> list[ServicePort]: ...

    def read_onu_config(self, port: PonPort, onu_id: int) -> OnuConfig: ...

    def apply(
        self, commands: Sequence[str], record: WriteRecorder, secret: SecretStr | None = None
    ) -> None:
        """Escribe en la OLT. Se detiene en el primer comando rechazado.

        ``secret`` va en los comandos que llevan ``SECRET_PLACEHOLDER``. Nunca se registra.
        """
        ...


class OnuPlanner(Protocol):
    """Genera los comandos de cada escritura, sin conectarse a la OLT."""

    def plan_provision(self, onu: OnuProvision) -> WritePlan: ...

    def plan_removal(self, onu: OnuRemoval) -> WritePlan: ...
