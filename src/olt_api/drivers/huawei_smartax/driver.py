"""Operaciones de lectura sobre una OLT Huawei SmartAX."""

from olt_api.drivers.base import (
    Board,
    CliSession,
    CommandError,
    OltVersion,
    OnuSignal,
    OnuStatus,
    ParseError,
    PonPort,
    UnconfiguredOnu,
)
from olt_api.drivers.huawei_smartax import commands, parsers

DEVICE_TYPE = "huawei_smartax"

# Así informa la OLT que no hay ONUs pendientes, o ninguna en un puerto: no es un fallo.
_NO_AUTOFIND_ONUS = "The automatically found ONTs do not exist"
_NO_PORT_ONUS = "The ONT does not exist"

# Puertos PON según las cuatro últimas letras del modelo de tarjeta.
# GPHF, GPUF, GPLF y GPSF: https://www.hua-network.com/news/huawei-gpon-service-boards-for-ma5800-olt
# CGHF: https://www.telecomate.com/h906cghf-xgpon-gpon-board
# MPLB (controladora) y PILA (alimentación) no tienen puertos PON.
_PON_PORTS = {"GPHF": 16, "GPUF": 16, "GPLF": 16, "GPSF": 16, "CGHF": 16, "MPLB": 0, "PILA": 0}


class HuaweiSmartAxDriver:
    """Trabaja sobre una sesión ya abierta."""

    def __init__(self, session: CliSession) -> None:
        self._session = session

    def read_version(self) -> OltVersion:
        return parsers.parse_version(self._run(commands.display_version()))

    def read_boards(self) -> list[Board]:
        return parsers.parse_boards(self._run(commands.display_boards(frame=0)))

    def pon_ports(self, board: Board) -> list[PonPort] | None:
        count = _PON_PORTS.get(board.name[-4:])
        if count is None:
            return None
        return [PonPort(slot=board.slot, port=port) for port in range(count)]

    def read_unconfigured_onus(self) -> list[UnconfiguredOnu]:
        try:
            output = self._run(commands.display_autofind())
        except CommandError as exc:
            if _NO_AUTOFIND_ONUS in exc.message:
                return []
            raise
        return parsers.parse_unconfigured_onus(output)

    def read_onus(self, port: PonPort) -> list[OnuStatus]:
        try:
            output = self._run(commands.display_onu_summary(port))
        except CommandError as exc:
            if _NO_PORT_ONUS in exc.message:
                return []
            raise
        onus = parsers.parse_onu_summary(output)
        if any(onu.port != port for onu in onus):
            raise ParseError(f"La OLT devolvió ONUs de un puerto distinto de {port}.", output)
        return onus

    def read_signals(self, port: PonPort) -> list[OnuSignal]:
        """Entra en la interfaz GPON para consultar, sin cambiar la configuración."""
        context = commands.enter_gpon_interface(port)
        self._check(context, self._session.enter(context))
        output = self._run(commands.display_optical_info(port))
        self._session.leave()
        return parsers.parse_optical_info(output, port)

    def _run(self, command: str) -> str:
        output = self._session.run(command)
        self._check(command, output)
        return output

    @staticmethod
    def _check(command: str, output: str) -> None:
        if error := parsers.find_error(output):
            raise CommandError(command, error)
