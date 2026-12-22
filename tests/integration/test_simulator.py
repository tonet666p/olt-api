"""Comprueba que olt-sim responde a Netmiko. Se ejecuta con ``pytest -m sim``."""

from collections.abc import Iterator

import pytest
from netmiko import BaseConnection, ConnectHandler

pytestmark = pytest.mark.sim


def _connect(device_type: str, port: int) -> BaseConnection:
    return ConnectHandler(
        device_type=device_type,
        host="127.0.0.1",
        port=port,
        username="admin",
        password="admin",
        conn_timeout=10,
    )


@pytest.fixture
def huawei() -> Iterator[BaseConnection]:
    with _connect("huawei_smartax", 6000) as connection:
        yield connection


@pytest.fixture
def zte() -> Iterator[BaseConnection]:
    with _connect("zte_zxros", 6001) as connection:
        yield connection


def test_huawei_lists_unconfigured_onus(huawei: BaseConnection) -> None:
    output = huawei.send_command("display ont autofind all", read_timeout=10)
    assert "48575443A1B2C3D4" in output


def test_huawei_enters_and_leaves_config_mode(huawei: BaseConnection) -> None:
    huawei.enable()
    huawei.config_mode()
    assert huawei.check_config_mode()
    huawei.exit_config_mode()
    assert not huawei.check_config_mode()


def test_zte_lists_unconfigured_onus(zte: BaseConnection) -> None:
    assert zte.find_prompt() == "ZXAN#"
    assert "ZTEGC8B71234" in zte.send_command("show gpon onu uncfg", read_timeout=10)


def test_zte_reports_an_invalid_command_as_text(zte: BaseConnection) -> None:
    assert "%Error" in zte.send_command("show algo-que-no-existe", read_timeout=10)
