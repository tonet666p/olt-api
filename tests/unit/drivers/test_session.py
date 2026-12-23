from unittest.mock import MagicMock

import pytest
from netmiko.exceptions import (
    NetmikoAuthenticationException,
    NetmikoTimeoutException,
    ReadTimeout,
)

from olt_api.drivers import session
from olt_api.drivers.base import (
    CliSession,
    OltAuthenticationError,
    OltHostKeyError,
    OltSessionError,
    OltUnreachableError,
)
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
