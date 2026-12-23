"""OLT en memoria: las pruebas cambian sus datos y el worker los lee como de un equipo."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from olt_api.db.models import Olt
from olt_api.drivers.base import (
    Board,
    OltDriver,
    OltError,
    OltVersion,
    OnuSignal,
    OnuStatus,
    PonPort,
    UnconfiguredOnu,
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
    """Cumple ``OltDriver`` y ``OltReader``."""

    def __init__(self) -> None:
        self.boards = [Board(slot=1, name="H901GPHF", status="Normal", online=None)]
        self.onus: dict[PonPort, list[OnuStatus] | OltError] = {PORT: [], OTHER_PORT: []}
        self.signals: list[OnuSignal] = []
        self.unconfigured: list[UnconfiguredOnu] | OltError = []
        self.connection_error: Exception | None = None
        self.sessions = 0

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
