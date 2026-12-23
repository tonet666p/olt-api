"""OLT en memoria: las pruebas cambian sus datos y el worker los lee como de un equipo."""

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr

from olt_api.db.models import Olt
from olt_api.drivers.base import (
    Board,
    DhcpWan,
    OltDriver,
    OltError,
    OltVersion,
    OnuConfig,
    OnuSignal,
    OnuStatus,
    PonPort,
    PppoeWan,
    ServicePort,
    UnconfiguredOnu,
    WriteRecorder,
)

PORT = PonPort(slot=1, port=0)
OTHER_PORT = PonPort(slot=1, port=1)


def make_onu(
    serial: str, onu_id: int = 1, *, port: PonPort = PORT, online: bool = True
) -> OnuStatus:
    return OnuStatus(
        port=port,
        onu_id=onu_id,
        serial_number=serial,
        run_state="online" if online else "offline",
        model="EG8145V5",
        description=f"cliente_{onu_id}",
        distance_m=500,
        onu_rx_dbm=-20.5,
        onu_tx_dbm=2.0,
        last_up_at=datetime(2026, 12, 21, 18, 55, 42),
        last_down_at=None,
        last_down_cause=None,
    )


def make_signal(onu_id: int, olt_rx_dbm: float) -> OnuSignal:
    return OnuSignal(
        port=PORT,
        onu_id=onu_id,
        onu_rx_dbm=-20.0,
        onu_tx_dbm=2.0,
        olt_rx_dbm=olt_rx_dbm,
        temperature_c=45,
        voltage_v=3.3,
        bias_current_ma=5,
        distance_m=500,
    )


class FakeOlt:
    """Cumple ``OltDriver`` y ``OltAccess``. Entiende los comandos de escritura de Huawei."""

    def __init__(self) -> None:
        self.boards = [Board(slot=1, name="H901GPHF", status="Normal", online=None)]
        self.onus: dict[PonPort, list[OnuStatus] | OltError] = {PORT: [], OTHER_PORT: []}
        self.signals: list[OnuSignal] = []
        self.unconfigured: list[UnconfiguredOnu] | OltError = []
        self.connection_error: Exception | None = None
        self.sessions = 0
        self.services: dict[int, tuple[PonPort, int, str]] = {}
        # Comandos recibidos, y error al recibir el que empiece así. Con ``applied``, el
        # comando se aplica igual, como cuando se corta la conexión justo después.
        self.written: list[str] = []
        # La última contraseña recibida, y la conexión de cada ONU.
        self.secret: SecretStr | None = None
        self.wans: dict[tuple[PonPort, int], PppoeWan | DhcpWan] = {}
        self.write_errors: dict[str, OltError] = {}
        self.applied = False
        self.ignored: tuple[str, ...] = ()
        self.before_write: Callable[[], None] = lambda: None

    def __call__[T](
        self, olt: Olt, operation: Callable[[OltDriver], T], on_command: Callable[[str], None], /
    ) -> T:
        self.sessions += 1
        on_command("display version")
        if self.connection_error:
            raise self.connection_error
        return operation(self)

    def detect(self, serial: str) -> None:
        self.unconfigured = [
            UnconfiguredOnu(
                port=PORT,
                serial_number=serial,
                vendor_id="HWTC",
                model=None,
                software_version=None,
                detected_at=datetime(2026, 12, 22, 16, tzinfo=UTC),
            )
        ]

    def read_version(self) -> OltVersion:
        return OltVersion(
            product="MA5800-X7", software_version="R018", patch="SPH613", uptime=timedelta(1)
        )

    def read_boards(self) -> list[Board]:
        return self.boards

    def pon_ports(self, board: Board) -> list[PonPort] | None:
        return [port for port in self.onus if port.slot == board.slot] or None

    def read_unconfigured_onus(self) -> list[UnconfiguredOnu]:
        if isinstance(self.unconfigured, OltError):
            raise self.unconfigured
        return self.unconfigured

    def read_onus(self, port: PonPort) -> list[OnuStatus]:
        onus = self.onus[port]
        if isinstance(onus, OltError):
            raise onus
        return onus

    def read_signals(self, port: PonPort) -> list[OnuSignal]:
        return self.signals

    def read_service_ports(self, port: PonPort, onu_id: int) -> list[ServicePort]:
        found = []
        for index, (service_port, service_onu, command) in self.services.items():
            if (service_port, service_onu) == (port, onu_id):
                vlan, gemport, user_vlan = map(
                    int, re.findall(r"(?:[^-]vlan|gemport|user-vlan) (\d+)", command)
                )
                found.append(
                    ServicePort(index=index, vlan=vlan, gemport=gemport, user_vlan=user_vlan)
                )
        return found

    def read_onu_config(self, port: PonPort, onu_id: int) -> OnuConfig:
        service_ports = {
            s.index: self.services[s.index][2] for s in self.read_service_ports(port, onu_id)
        }
        add = f"ont add {port.port} {onu_id} ..."
        return OnuConfig(
            commands=(add, *service_ports.values()),
            service_ports=service_ports,
            wan=self.wans.get((port, onu_id)),
        )

    def apply(
        self, commands: Sequence[str], record: WriteRecorder, secret: SecretStr | None = None
    ) -> None:
        self.secret = secret
        if not self.written:
            self.before_write()
        card = "0/0"
        for command in commands:
            self.written.append(command)
            record(command, None)
            error = next(
                (e for prefix, e in self.write_errors.items() if command.startswith(prefix)), None
            )
            if command.startswith("interface gpon "):
                card = command.split()[-1]
            if (error is None or self.applied) and not command.startswith(self.ignored or "-"):
                self._execute(command, card)
            if error:
                raise error
            record(command, "ok")

    def _execute(self, command: str, card: str) -> None:
        words = command.split()
        if command.startswith("ont ") and words[1] != "port":
            port = _port(f"{card}/{words[2]}")
            onus = self.onus[port]
            assert isinstance(onus, list)
            if words[1] == "ipconfig":
                vlan = int(words[8])
                self.wans[port, int(words[3])] = (
                    PppoeWan(vlan=vlan, username=words[13].strip('"'))
                    if words[6] == "pppoe"
                    else DhcpWan(vlan=vlan)
                )
            elif words[1] == "add":
                serial = words[5].strip('"')
                self.onus[port] = [*onus, make_onu(serial, int(words[3]), port=port, online=False)]
            elif words[1] == "delete":
                self.onus[port] = [onu for onu in onus if onu.onu_id != int(words[3])]
        elif command.startswith("undo service-port "):
            target = (_port(words[3]), int(words[5]))
            self.services = {i: s for i, s in self.services.items() if s[:2] != target}
        elif match := re.match(r"service-port (?:(\d+) )?vlan \d+ gpon (\S+) ont (\d+)", command):
            index = int(match[1]) if match[1] else max(self.services, default=0) + 1
            rest = command.split("vlan ", 1)[1]
            full = f"service-port {index} vlan {rest}"
            self.services[index] = (_port(match[2]), int(match[3]), full)


def _port(text: str) -> PonPort:
    frame, slot, port = map(int, text.split("/"))
    return PonPort(frame=frame, slot=slot, port=port)
