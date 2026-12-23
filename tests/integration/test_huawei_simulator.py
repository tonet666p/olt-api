"""Driver de Huawei contra olt-sim, que responde con las capturas de una MA5800-X7."""

from collections.abc import Iterator

import pytest

from olt_api.drivers.base import CommandError, PonPort
from olt_api.drivers.huawei_smartax.driver import DEVICE_TYPE, HuaweiSmartAxDriver
from olt_api.drivers.session import ConnectionParams, open_session

pytestmark = pytest.mark.sim

PORT = PonPort(slot=1, port=0)


@pytest.fixture
def driver() -> Iterator[HuaweiSmartAxDriver]:
    params = ConnectionParams(
        device_type=DEVICE_TYPE,
        host="127.0.0.1",
        port=6000,
        username="admin",
        password="admin",
        read_timeout=10,
        ssh_strict=False,
    )
    with open_session(params, lambda _: None) as session:
        yield HuaweiSmartAxDriver(session)


def test_all_reads_share_one_session(driver: HuaweiSmartAxDriver) -> None:
    assert driver.read_version().product == "MA5800-X7"
    assert 1 in {board.slot for board in driver.read_boards()}
    onus = driver.read_onus(PORT)
    signals = driver.read_signals(PORT)
    # La OLT solo mide las ONUs en línea.
    assert [onu.onu_id for onu in onus if onu.run_state == "online"] == [
        signal.onu_id for signal in signals
    ]
    # Después de entrar en la interfaz GPON la sesión sigue sirviendo.
    assert len(driver.read_unconfigured_onus()) == 2


def test_an_unknown_command_is_an_error(driver: HuaweiSmartAxDriver) -> None:
    with pytest.raises(CommandError):
        driver.read_onus(PonPort(slot=9, port=9))
