"""Sesiones SSH con las OLTs. Es el único módulo que importa Netmiko.

Todo es síncrono: desde código ``async`` se llama con ``asyncio.to_thread``.
"""

import logging
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from netmiko import BaseConnection, ConnectHandler
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoBaseException,
    NetmikoTimeoutException,
    ReadException,
)
from pydantic import BaseModel, ConfigDict, SecretStr

from olt_api.drivers.base import (
    SECRET_PLACEHOLDER,
    CliSession,
    OltAuthenticationError,
    OltHostKeyError,
    OltSessionError,
    OltUnreachableError,
)

logger = logging.getLogger(__name__)

# Espera en segundos antes de cada reintento de una lectura.
RETRY_DELAYS = (1.0, 3.0)

type CommandLog = Callable[[str], None]

_CONFIG_PROMPT = r"\)#\s*$"
_CONFIRMATION = r"\(y/n\)\s*\[[yn]\]\s*:\s*$"

_HOST_KEY_ERROR = re.compile(r"not found in known_hosts|Host key for server .* does not match")


class ConnectionParams(BaseModel):
    model_config = ConfigDict(frozen=True)

    device_type: str
    host: str
    port: int = 22
    username: str
    password: SecretStr
    conn_timeout: float = 10
    read_timeout: float = 60
    ssh_strict: bool = True


@contextmanager
def _translate_errors() -> Iterator[None]:
    try:
        yield
    except NetmikoAuthenticationException as exc:
        raise OltAuthenticationError("La OLT rechazó las credenciales.") from exc
    except (NetmikoTimeoutException, ReadException, OSError) as exc:
        # Netmiko presenta como timeout el rechazo de la clave de host.
        if _HOST_KEY_ERROR.search(str(exc)):
            raise OltHostKeyError("La clave de host no es la conocida.") from exc
        raise OltUnreachableError("No hay respuesta de la OLT.") from exc
    except (NetmikoBaseException, ValueError) as exc:
        # Netmiko lanza ValueError cuando no consigue cambiar de modo.
        raise OltSessionError("La sesión no llegó al modo esperado.") from exc


class NetmikoSession:
    def __init__(
        self, connection: BaseConnection, read_timeout: float, on_command: CommandLog
    ) -> None:
        self._connection = connection
        self._read_timeout = read_timeout
        self._on_command = on_command

    def run(self, command: str) -> str:
        self._on_command(command)
        with _translate_errors():
            return str(self._connection.send_command(command, read_timeout=self._read_timeout))

    def enter(self, context: str) -> str:
        self._on_command(context)
        with _translate_errors():
            self._connection.config_mode()
            # El prompt cambia al entrar, así que no sirve el que Netmiko esperaría.
            return str(
                self._connection.send_command(
                    context, expect_string=r"\)#", read_timeout=self._read_timeout
                )
            )

    def configure(self, command: str, secret: SecretStr | None = None) -> str:
        self._on_command(command)
        if secret is not None:
            command = command.replace(SECRET_PLACEHOLDER, secret.get_secret_value())
        with _translate_errors():
            self._connection.config_mode()
            return str(
                self._connection.send_command(
                    command,
                    # El prompt cambia con el submodo, y algunos comandos preguntan antes.
                    expect_string=f"(?:{_CONFIG_PROMPT}|{_CONFIRMATION})",
                    read_timeout=self._read_timeout,
                )
            )

    def confirm(self) -> str:
        self._on_command("y")
        with _translate_errors():
            return str(
                self._connection.send_command(
                    "y",
                    expect_string=_CONFIG_PROMPT,
                    read_timeout=self._read_timeout,
                    cmd_verify=False,
                )
            )

    def leave(self) -> None:
        with _translate_errors():
            self._connection.exit_config_mode()


@contextmanager
def open_session(params: ConnectionParams, on_command: CommandLog) -> Iterator[CliSession]:
    """Abre una sesión en modo privilegiado y la cierra siempre.

    ``on_command`` recibe cada comando justo antes de enviarlo, también si luego falla.
    No recibe los que usa Netmiko para cambiar de modo, como ``enable`` o ``config``.
    """
    with _translate_errors():
        connection = ConnectHandler(
            device_type=params.device_type,
            host=params.host,
            port=params.port,
            username=params.username,
            password=params.password.get_secret_value(),
            conn_timeout=params.conn_timeout,
            ssh_strict=params.ssh_strict,
            system_host_keys=params.ssh_strict,
        )
    try:
        with _translate_errors():
            connection.enable()
        yield NetmikoSession(connection, params.read_timeout, on_command)
    finally:
        connection.disconnect()


def read_with_retries[T](
    params: ConnectionParams, operation: Callable[[CliSession], T], on_command: CommandLog
) -> T:
    """Ejecuta una lectura y, si la OLT no responde, la repite en una sesión nueva.

    Es solo para lecturas: una escritura no se reintenta, porque un timeout no
    dice si el comando se aplicó.
    """
    for attempt, delay in enumerate(RETRY_DELAYS, start=1):
        try:
            with open_session(params, on_command) as session:
                return operation(session)
        except OltUnreachableError:
            logger.warning("Lectura sin respuesta (intento %d); se reintenta", attempt)
            time.sleep(delay)
    with open_session(params, on_command) as session:
        return operation(session)
