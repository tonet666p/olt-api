from datetime import datetime, timedelta
from pathlib import Path

import pytest

from olt_api.drivers.base import ParseError, PonPort
from olt_api.drivers.huawei_smartax import parsers

FIXTURES = Path(__file__).parents[2] / "fixtures" / "huawei_smartax"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_version() -> None:
    version = parsers.parse_version(load("V100R018/version.txt"))
    assert version.product == "MA5800-X7"
    assert version.software_version == "MA5800V100R018C00"
    assert version.patch == "SPH613"
    assert version.uptime == timedelta(days=57, hours=5, minutes=22, seconds=41)


def test_version_from_ntc_templates() -> None:
    version = parsers.parse_version(load("ntc_templates/version.txt"))
    assert (version.product, version.patch) == ("MA5608T", "QEF227")


def test_boards_skip_empty_slots() -> None:
    boards = {board.slot: board for board in parsers.parse_boards(load("V100R018/board.txt"))}
    assert sorted(boards) == [1, 2, 3, 8, 9, 10, 11]
    assert boards[1].name == "H906CGHF"
    assert boards[9].status == "Standby_normal"
    assert boards[9].subtypes == ()
    assert boards[9].online is None


def test_boards_with_subtype_and_offline() -> None:
    boards = parsers.parse_boards(load("ntc_templates/board.txt"))
    assert [board.slot for board in boards] == [0, 2, 3, 4]
    assert boards[3].subtypes == ("CPCF",)
    assert boards[3].online is False


def test_unconfigured_onus() -> None:
    onus = parsers.parse_unconfigured_onus(load("V100R018/autofind.txt"))
    assert [str(onu.port) for onu in onus] == ["0/3/9", "0/3/9"]
    assert onus[0].serial_number == "4143484700000001"
    assert onus[1].model == "EG8145V5"
    assert onus[1].software_version == "V5R019C10S350"
    assert onus[1].detected_at == datetime.fromisoformat("2026-12-22T11:23:01-05:00")


def test_unconfigured_onus_without_total() -> None:
    onus = parsers.parse_unconfigured_onus(load("ntc_templates/autofind.txt"))
    assert [onu.serial_number for onu in onus] == ["4857544311E70E9A", "48575443DE135E2D"]


def test_unconfigured_onus_rejects_a_missing_block() -> None:
    output = load("V100R018/autofind.txt").replace("ONT is 2", "ONT is 3")
    with pytest.raises(ParseError):
        parsers.parse_unconfigured_onus(output)


def test_onu_summary() -> None:
    onus = {onu.onu_id: onu for onu in parsers.parse_onu_summary(load("V100R018/onu_summary.txt"))}
    assert len(onus) == 18
    assert sum(onu.run_state == "online" for onu in onus.values()) == 9

    online = onus[1]
    assert online.port == PonPort(slot=1, port=0)
    assert online.serial_number == "4857544300000002"
    assert online.description == "APELLIDO UNO, NOMBRES"
    assert (online.onu_rx_dbm, online.onu_tx_dbm, online.distance_m) == (-23.46, 2.0, 640)
    assert online.last_down_at == datetime(2026, 12, 21, 13, 6, 7)
    assert online.last_down_cause == "LOSi/LOBi"

    never_seen = onus[0]
    assert never_seen.run_state == "offline"
    assert (never_seen.model, never_seen.last_up_at, never_seen.last_down_cause) == (None,) * 3
    assert (never_seen.onu_rx_dbm, never_seen.distance_m) == (None, None)

    without_power = onus[3]
    assert without_power.run_state == "online"
    assert (without_power.onu_rx_dbm, without_power.distance_m) == (None, 761)


def test_onu_summary_without_description() -> None:
    output = load("V100R018/onu_summary.txt").replace("APELLIDO UNO, NOMBRES", "")
    assert parsers.parse_onu_summary(output)[1].description is None


def test_onu_summary_with_two_ports() -> None:
    onus = parsers.parse_onu_summary(load("ntc_templates/onu_summary_two_ports.txt"))
    assert [(str(onu.port), onu.description) for onu in onus] == [
        ("0/2/11", "huawei_ont_0"),
        ("0/2/12", "huawei_ont_1"),
    ]


def test_onu_summary_keeps_a_cause_with_spaces() -> None:
    onus = parsers.parse_onu_summary(load("ntc_templates/onu_summary_truncated_cause.txt"))
    assert len(onus) == 23
    assert onus[18].last_down_cause == "ONT is reset by ONT comma"


def test_onu_summary_rejects_ambiguous_dates() -> None:
    with pytest.raises(ParseError):
        parsers.parse_onu_summary(load("ntc_templates/onu_summary_ambiguous_dates.txt"))


@pytest.mark.parametrize(
    "lost",
    [
        "  7    online  2026-12-21 16:14:04 -                   -                        \n",
        "  7   4857544300000008 EG8145V5         577   -21.08/1.98  clientesiete_zone_VLA\n",
    ],
)
def test_onu_summary_rejects_a_lost_row(lost: str) -> None:
    output = load("V100R018/onu_summary.txt")
    assert lost in output
    with pytest.raises(ParseError):
        parsers.parse_onu_summary(output.replace(lost, ""))


def test_optical_info() -> None:
    port = PonPort(slot=1, port=0)
    output = load("V100R018/optical_info.txt")
    signals = {signal.onu_id: signal for signal in parsers.parse_optical_info(output, port)}
    assert sorted(signals) == [1, 2, 3, 7, 9, 13, 22, 26, 33]
    first = signals[1]
    assert first.port == port
    assert (first.onu_rx_dbm, first.onu_tx_dbm, first.olt_rx_dbm) == (-23.46, 2.09, -30.0)
    assert (first.temperature_c, first.voltage_v, first.bias_current_ma) == (41, 3.36, 5)
    # Hay ONUs que no informan su medición; la de la OLT sí llega.
    assert (signals[3].onu_rx_dbm, signals[3].olt_rx_dbm) == (None, -24.69)


def test_output_without_the_interactive_preamble() -> None:
    output = load("V100R018/onu_summary.txt")
    without = output.split("display ont info summary 0/1/0\n")[1]
    assert parsers.parse_onu_summary(without) == parsers.parse_onu_summary(output)


def test_optical_info_from_ntc_templates() -> None:
    output = load("ntc_templates/optical_info.txt")
    signals = parsers.parse_optical_info(output, PonPort(slot=1, port=0))
    assert len(signals) == 10
    assert signals[0].olt_rx_dbm == -22.68


@pytest.mark.parametrize("output", ["", "\n", "  texto que no es una tabla\n"])
def test_unexpected_output_is_never_an_empty_list(output: str) -> None:
    port = PonPort(slot=1, port=0)
    for parse in (
        parsers.parse_version,
        parsers.parse_boards,
        parsers.parse_unconfigured_onus,
        parsers.parse_onu_summary,
        lambda text: parsers.parse_optical_info(text, port),
    ):
        with pytest.raises(ParseError) as error:
            parse(output)
        assert error.value.output == output


@pytest.mark.parametrize(
    "output",
    [
        "  Failure: The ONT does not exist",
        "  % Unknown command, the error locates at '^'",
        "\n  Unknown command\n",
        "  Parameter error",
        "  Incomplete command",
        "  Too many parameters",
    ],
)
def test_find_error(output: str) -> None:
    assert parsers.find_error(output) == output.strip()


@pytest.mark.parametrize("name", ["board", "autofind", "onu_summary", "optical_info", "version"])
def test_find_error_ignores_good_output(name: str) -> None:
    assert parsers.find_error(load(f"V100R018/{name}.txt")) is None
