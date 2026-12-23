from pathlib import Path

import pytest
from pydantic import SecretStr

from olt_api.drivers.base import Board, CommandError, OltDriver, ParseError, PonPort
from olt_api.drivers.huawei_smartax import commands
from olt_api.drivers.huawei_smartax.driver import HuaweiSmartAxDriver

FIXTURES = Path(__file__).parents[2] / "fixtures" / "huawei_smartax"
PORT = PonPort(slot=1, port=0)


class FakeSession:
    """Responde con textos fijos y anota lo que se envió."""

    def __init__(self, outputs: dict[str, str]) -> None:
        self.outputs = outputs
        self.sent: list[str] = []

    def run(self, command: str) -> str:
        self.sent.append(command)
        return self.outputs[command]

    def enter(self, context: str) -> str:
        return self.run(context)

    def configure(self, command: str, secret: SecretStr | None = None) -> str:
        return self.run(command)

    def confirm(self) -> str:
        return self.run("y")

    def leave(self) -> None:
        self.sent.append("<leave>")


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


def test_commands() -> None:
    port = PonPort(slot=3, port=15)
    assert commands.display_version() == "display version"
    assert commands.display_boards(0) == "display board 0"
    assert commands.display_autofind() == "display ont autofind all"
    assert commands.display_onu_summary(port) == "display ont info summary 0/3/15"
    assert commands.enter_gpon_interface(port) == "interface gpon 0/3"
    assert commands.display_optical_info(port) == "display ont optical-info 15 all"


def test_no_unconfigured_onus() -> None:
    session = FakeSession({"display ont autofind all": fixture("sintetica/autofind_empty")})
    assert HuaweiSmartAxDriver(session).read_unconfigured_onus() == []


def test_another_autofind_failure_is_an_error() -> None:
    session = FakeSession({"display ont autofind all": "  Failure: System is busy"})
    with pytest.raises(CommandError, match="System is busy"):
        HuaweiSmartAxDriver(session).read_unconfigured_onus()


def test_a_port_without_onus_is_empty() -> None:
    port = PonPort(slot=1, port=12)
    session = FakeSession(
        {"display ont info summary 0/1/12": fixture("V100R018/onu_summary_empty")}
    )
    assert HuaweiSmartAxDriver(session).read_onus(port) == []


def test_another_summary_failure_is_an_error() -> None:
    session = FakeSession({"display ont info summary 0/1/0": "  Failure: System is busy"})
    with pytest.raises(CommandError, match="System is busy"):
        HuaweiSmartAxDriver(session).read_onus(PORT)


def test_onus_from_another_port_are_rejected() -> None:
    session = FakeSession({"display ont info summary 0/1/7": fixture("V100R018/onu_summary")})
    with pytest.raises(ParseError):
        HuaweiSmartAxDriver(session).read_onus(PonPort(slot=1, port=7))


def test_signals_are_read_inside_the_gpon_interface() -> None:
    session = FakeSession(
        {
            "interface gpon 0/1": "",
            "display ont optical-info 0 all": fixture("V100R018/optical_info"),
        }
    )
    driver: OltDriver = HuaweiSmartAxDriver(session)
    assert len(driver.read_signals(PORT)) == 9
    assert session.sent == ["interface gpon 0/1", "display ont optical-info 0 all", "<leave>"]


def test_signals_stop_if_the_interface_does_not_exist() -> None:
    session = FakeSession({"interface gpon 0/1": "  Failure: Board type is invalid"})
    with pytest.raises(CommandError):
        HuaweiSmartAxDriver(session).read_signals(PORT)
    assert session.sent == ["interface gpon 0/1"]


@pytest.mark.parametrize(
    ("name", "count"),
    [("H901GPHF", 16), ("H906CGHF", 16), ("H903MPLB", 0), ("H903PILA", 0), ("H901XXXX", None)],
)
def test_pon_ports_of_each_board(name: str, count: int | None) -> None:
    board = Board(slot=3, name=name, status="Normal", online=None)
    ports = HuaweiSmartAxDriver(FakeSession({})).pon_ports(board)
    assert ports == (None if count is None else [PonPort(slot=3, port=p) for p in range(count)])
