"""Driver de Huawei contra olt-sim, que responde con las capturas de una MA5800-X7."""

from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from olt_api.drivers.base import (
    CommandError,
    OnuProvision,
    OnuRemoval,
    OnuService,
    PonPort,
    PppoeWan,
)
from olt_api.drivers.huawei_smartax import commands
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


def test_provision_and_removal_are_accepted(driver: HuaweiSmartAxDriver) -> None:
    """Solo prueba el envío: el simulador no guarda el alta, así que no se puede verificar."""
    serial = "48575443A1B2C3D4"
    provision = commands.plan_provision(
        OnuProvision(
            port=PORT,
            onu_id=40,
            serial_number=serial,
            description="cliente-prueba",
            line_profile_id=10,
            service_profile_id=10,
            services=(OnuService(vlan=110, user_vlan=110, gemport=1),),
            wan=PppoeWan(vlan=110, username="cliente1"),
            lan_ports=1,
        )
    )
    removal = commands.plan_removal(OnuRemoval(port=PORT, onu_id=40, serial_number=serial))
    sent: list[str] = []
    for plan in (provision, removal):
        driver.apply(
            [*plan.commands, plan.save],
            lambda command, output: None if output is None else sent.append(command),
            # El simulador solo conoce el comando con esta contraseña.
            SecretStr("clave-de-prueba"),
        )
    assert sent == [*provision.commands, "save", *removal.commands, "save"]
    # Al terminar, la sesión sigue sirviendo para verificar.
    assert len(driver.read_onus(PORT)) == 18


def test_a_rejected_write_stops(driver: HuaweiSmartAxDriver) -> None:
    sent: list[str] = []
    with pytest.raises(CommandError):
        driver.apply(["ont delete 0 99", "save"], lambda command, _: sent.append(command))
    assert set(sent) == {"ont delete 0 99"}


def test_backup_of_a_captured_onu(driver: HuaweiSmartAxDriver) -> None:
    config = driver.read_onu_config(PORT, 1)
    assert set(config.service_ports) == {s.index for s in driver.read_service_ports(PORT, 1)}
    assert len(config.commands) == 12
