import re
from unittest.mock import MagicMock

import pytest
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException,
    ReadTimeout,
)
from pydantic import SecretStr

from olt_api.drivers import session
from olt_api.drivers.base import (
    CliSession,
    OltAuthenticationError,
    OltHostKeyError,
    OltSessionError,
    OltUnreachableError,
)
from olt_api.drivers.registry import write_olt
from olt_api.drivers.session import ConnectionParams, open_session, read_with_retries

PARAMS = ConnectionParams(
    device_type="huawei_smartax", host="127.0.0.1", username="admin", password="secreta"
)


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock = MagicMock()
    monkeypatch.setattr(session, "ConnectHandler", mock)
    monkeypatch.setattr(session, "RETRY_DELAYS", (0.0, 0.0))
    return mock


@pytest.fixture
def commands() -> list[str]:
    return []


def show(cli: CliSession) -> str:
    return cli.run("display version")


def test_password_is_not_shown() -> None:
    assert "secreta" not in repr(PARAMS)


def test_session_is_privileged_verifies_the_host_key_and_closes(
    connect: MagicMock, commands: list[str]
) -> None:
    connection = connect.return_value
    connection.send_command.return_value = "salida"
    with open_session(PARAMS, commands.append) as cli:
        assert show(cli) == "salida"
        connection.disconnect.assert_not_called()
    connection.enable.assert_called_once()
    connection.disconnect.assert_called_once()
    assert connect.call_args.kwargs["ssh_strict"] is True
    assert connect.call_args.kwargs["system_host_keys"] is True


def test_a_read_is_retried_in_a_new_session(connect: MagicMock, commands: list[str]) -> None:
    connect.return_value.send_command.side_effect = [ReadTimeout("lento"), "salida"]
    assert read_with_retries(PARAMS, show, commands.append) == "salida"
    assert connect.call_count == 2
    assert connect.return_value.disconnect.call_count == 2
    # El que falló también se envió.
    assert commands == ["display version"] * 2


def test_a_read_gives_up_after_two_retries(connect: MagicMock, commands: list[str]) -> None:
    connect.side_effect = NetmikoTimeoutException("sin respuesta")
    with pytest.raises(OltUnreachableError):
        read_with_retries(PARAMS, show, commands.append)
    assert connect.call_count == 3


def test_a_configuration_question_is_answered(connect: MagicMock, commands: list[str]) -> None:
    question = "  Are you sure to release service virtual port(s)? (y/n)[n]:"
    connection = connect.return_value
    connection.send_command.return_value = question
    with open_session(PARAMS, commands.append) as cli:
        assert cli.configure("undo service-port port 0/1/0 ont 2") == question
        expected = connection.send_command.call_args.kwargs["expect_string"]
        for ending in (question, "MA5800-X7(config)#", "MA5800-X7(config-if-gpon-0/1)#"):
            assert re.search(expected, f"salida\n{ending}")
        # Ni a mitad de la salida ni en modo privilegiado.
        assert not re.search(expected, "MA5800-X7(config)#undo service-port\nMA5800-X7#")
        cli.confirm()
    connection.config_mode.assert_called_once()
    assert commands == ["undo service-port port 0/1/0 ont 2", "y"]


def test_the_secret_is_sent_but_not_logged(connect: MagicMock, commands: list[str]) -> None:
    connect.return_value.send_command.return_value = ""
    with open_session(PARAMS, commands.append) as cli:
        cli.configure('password "******"', SecretStr("clave-pppoe"))
    assert connect.return_value.send_command.call_args.args == ('password "clave-pppoe"',)
    assert commands == ['password "******"']


def test_a_write_is_never_retried(connect: MagicMock, commands: list[str]) -> None:
    connect.return_value.send_command.side_effect = ReadTimeout("lento")
    with pytest.raises(OltUnreachableError):
        write_olt(PARAMS, lambda driver: driver.apply(["save"], lambda *_: None), commands.append)
    assert (connect.call_count, commands) == (1, ["save"])


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (NetmikoAuthenticationException("no"), OltAuthenticationError),
        (
            NetmikoTimeoutException("Server '[127.0.0.1]:22' not found in known_hosts"),
            OltHostKeyError,
        ),
        (ValueError("Failed to enter enable mode."), OltSessionError),
    ],
)
def test_other_failures_are_not_retried(
    connect: MagicMock, commands: list[str], raised: Exception, expected: type[Exception]
) -> None:
    connect.side_effect = raised
    with pytest.raises(expected):
        read_with_retries(PARAMS, show, commands.append)
    assert connect.call_count == 1
