"""Operaciones sobre una OLT Huawei SmartAX."""

from collections.abc import Sequence

from pydantic import SecretStr

from olt_api.drivers.base import (
    SECRET_PLACEHOLDER,
    Board,
    CliSession,
    CommandError,
    OltVersion,
    OnuConfig,
    OnuSignal,
    OnuStatus,
    ParseError,
    PonPort,
    ServicePort,
    UnconfiguredOnu,
    WriteRecorder,
)
from olt_api.drivers.huawei_smartax import commands, parsers

DEVICE_TYPE = "huawei_smartax"

# Así informa la OLT que no hay ONUs pendientes, o ninguna en un puerto: no es un fallo.
_NO_AUTOFIND_ONUS = "The automatically found ONTs do not exist"
_NO_PORT_ONUS = "The ONT does not exist"
_NO_SERVICE_PORTS = "No service virtual port can be operated"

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

    def read_service_ports(self, port: PonPort, onu_id: int) -> list[ServicePort]:
        command = commands.display_service_ports(port, onu_id)
        output = self._session.configure(command)
        self._session.leave()
        try:
            self._check(command, output)
        except CommandError as exc:
            if _NO_SERVICE_PORTS in exc.message:
                return []
            raise
        return parsers.parse_service_ports(output, port, onu_id)

    def read_onu_config(self, port: PonPort, onu_id: int) -> OnuConfig:
        command = commands.display_onu_config(port, onu_id)
        output = self._session.configure(command)
        self._session.leave()
        self._check(command, output)
        return parsers.parse_onu_config(output, port, onu_id)

    def apply(
        self, commands: Sequence[str], record: WriteRecorder, secret: SecretStr | None = None
    ) -> None:
        for command in commands:
            record(command, None)
            if secret is not None and SECRET_PLACEHOLDER in command:
                # La OLT puede repetir el comando en su respuesta: solo se conserva el error.
                answer = self._session.configure(command, secret)
                output = parsers.find_error(answer) or ""
                if parsers.asks_confirmation(answer):
                    output = "(y/n)[n]:"
                output = output.replace(secret.get_secret_value(), SECRET_PLACEHOLDER)
            else:
                output = self._session.configure(command)
            if parsers.asks_confirmation(output):
                # Solo se acepta la pregunta conocida: otra podría avisar de algo peor.
                if not command.startswith("undo service-port port "):
                    record(command, output)
                    raise CommandError(command, "La OLT pidió una confirmación inesperada.")
                output += self._session.confirm()
            record(command, output)
            error = parsers.find_error(output) or parsers.find_unapplied(command, output)
            # Sin servicios que quitar, el resultado ya es el buscado.
            if error and not (command.startswith("undo ") and _NO_SERVICE_PORTS in error):
                raise CommandError(command, error)
        self._session.leave()

    def _run(self, command: str) -> str:
        output = self._session.run(command)
        self._check(command, output)
        return output

    @staticmethod
    def _check(command: str, output: str) -> None:
        if error := parsers.find_error(output):
            raise CommandError(command, error)
