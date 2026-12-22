from datetime import datetime, timedelta
from pathlib import Path

import pytest

from olt_api.drivers.base import ParseError, PonPort
from olt_api.drivers.huawei_smartax import parsers

FIXTURES = Path(__file__).parents[2] / "fixtures" / "huawei_smartax"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_version() -> None:
    version = parsers.parse_version(load("sintetica/version.txt"))
    assert version.product == "MA5800-X7"
    assert version.software_version == "MA5800V100R018C00"
    assert version.patch == "SPH507"
    assert version.uptime == timedelta(days=12, hours=3, minutes=4, seconds=5)


def test_version_from_ntc_templates() -> None:
    version = parsers.parse_version(load("ntc_templates/version.txt"))
    assert (version.product, version.patch) == ("MA5608T", "QEF227")


def test_boards_skip_empty_slots() -> None:
    boards = {board.slot: board for board in parsers.parse_boards(load("sintetica/board.txt"))}
    assert sorted(boards) == [1, 3, 8, 9, 18, 19]
    assert boards[3].status == "Auto_find"
    assert boards[8].subtypes == ("CPCF",)
    assert boards[8].online is None
    assert boards[9].online is False


def test_boards_from_ntc_templates() -> None:
    boards = parsers.parse_boards(load("ntc_templates/board.txt"))
    assert [board.slot for board in boards] == [0, 2, 3, 4]


def test_unconfigured_onus() -> None:
    onus = parsers.parse_unconfigured_onus(load("sintetica/autofind.txt"))
    assert [str(onu.port) for onu in onus] == ["0/0/0", "0/0/1"]
    assert onus[0].serial_number == "48575443A1B2C3D4"
    assert onus[0].model == "EG8145V5"
    assert onus[0].detected_at == datetime.fromisoformat("2026-12-22T09:10:41-05:00")


def test_unconfigured_onus_with_extra_fields_and_no_total() -> None:
    onus = parsers.parse_unconfigured_onus(load("ntc_templates/autofind.txt"))
    assert [onu.serial_number for onu in onus] == ["4857544311E70E9A", "48575443DE135E2D"]


def test_unconfigured_onus_rejects_a_missing_block() -> None:
    output = load("sintetica/autofind.txt").replace("ONT is 2", "ONT is 3")
    with pytest.raises(ParseError):
        parsers.parse_unconfigured_onus(output)


def test_onu_summary() -> None:
    first, offline, last = parsers.parse_onu_summary(load("sintetica/onu_summary.txt"))
    assert first.port == PonPort(slot=1, port=0)
    assert first.serial_number == "48575443AA000001"
    assert first.run_state == "online"
    assert first.description == "cliente prueba 1"
    assert (first.onu_rx_dbm, first.onu_tx_dbm, first.distance_m) == (-18.54, 2.21, 812)
    assert first.last_down_at is None

    assert offline.run_state == "offline"
    assert offline.last_down_cause == "dying-gasp"
    assert offline.last_down_at == datetime(2026, 12, 21, 22, 15, 30)
    assert (offline.onu_rx_dbm, offline.onu_tx_dbm, offline.distance_m) == (None, None, None)

    assert last.description is None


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
        "  1    offline 2026-12-19 10:00:00 2026-12-21 22:15:30 dying-gasp\n",
        "  1   48575443AA000002 EG8145V5         -     -/-          cliente-prueba-2\n",
    ],
)
def test_onu_summary_rejects_a_lost_row(lost: str) -> None:
    output = load("sintetica/onu_summary.txt")
    assert lost in output
    with pytest.raises(ParseError):
        parsers.parse_onu_summary(output.replace(lost, ""))


def test_optical_info() -> None:
    port = PonPort(slot=1, port=0)
    first, offline, _ = parsers.parse_optical_info(load("sintetica/optical_info.txt"), port)
    assert (first.port, first.onu_id) == (port, 0)
    assert (first.onu_rx_dbm, first.onu_tx_dbm, first.olt_rx_dbm) == (-18.54, 2.21, -20.13)
    assert (first.temperature_c, first.voltage_v, first.bias_current_ma) == (45, 3.26, 12)
    assert offline.onu_rx_dbm is None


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
    assert parsers.find_error(load(f"sintetica/{name}.txt")) is None
