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

# Así informa la OLT que no hay ONUs pendientes: no es un fallo.
_NO_AUTOFIND_ONUS = "The automatically found ONTs do not exist"


class HuaweiSmartAxDriver:
    """Trabaja sobre una sesión ya abierta. Tras un ``OltError`` hay que cerrarla."""

    def __init__(self, session: CliSession) -> None:
        self._session = session

    def read_version(self) -> OltVersion:
        return parsers.parse_version(self._run(commands.display_version()))

    def read_boards(self) -> list[Board]:
        return parsers.parse_boards(self._run(commands.display_boards(frame=0)))

    def read_unconfigured_onus(self) -> list[UnconfiguredOnu]:
        try:
            output = self._run(commands.display_autofind())
        except CommandError as exc:
            if _NO_AUTOFIND_ONUS in exc.message:
                return []
            raise
        return parsers.parse_unconfigured_onus(output)

    def read_onus(self, port: PonPort) -> list[OnuStatus]:
        output = self._run(commands.display_onu_summary(port))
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
