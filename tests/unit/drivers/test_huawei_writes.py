"""Comandos y respuestas de alta y baja. Las capturas marcadas ``sintetica`` no son de un equipo."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from olt_api.drivers.base import (
    CommandError,
    DhcpWan,
    OnuProvision,
    OnuRemoval,
    OnuService,
    ParseError,
    PonPort,
    PppoeWan,
)
from olt_api.drivers.huawei_smartax import commands, parsers
from olt_api.drivers.huawei_smartax.driver import HuaweiSmartAxDriver

FIXTURES = Path(__file__).parents[2] / "fixtures" / "huawei_smartax"
PORT = PonPort(slot=1, port=0)
SERIAL = "4857544300000003"
ONU: dict[str, Any] = {
    "port": PORT,
    "onu_id": 2,
    "serial_number": SERIAL,
    "description": "cliente_dos",
    "line_profile_id": 10,
    "service_profile_id": 20,
    "services": (OnuService(vlan=110, user_vlan=110, gemport=1),),
}
UNDO = "undo service-port port 0/1/0 ont 2"


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


class FakeSession:
    def __init__(self, outputs: dict[str, str]) -> None:
        self.outputs = outputs
        self.sent: list[str] = []

    def configure(self, command: str, secret: SecretStr | None = None) -> str:
        self.sent.append(command)
        return self.outputs.get(command, "")

    def confirm(self) -> str:
        return self.configure("y")

    def run(self, command: str) -> str:
        raise AssertionError(command)

    enter = run

    def leave(self) -> None:
        self.sent.append("<leave>")


def apply(session: FakeSession, *lines: str) -> list[tuple[str, str | None]]:
    record: list[tuple[str, str | None]] = []
    HuaweiSmartAxDriver(session).apply(lines, lambda *entry: record.append(entry))
    return record


def test_provision_plan() -> None:
    limited = OnuService(
        vlan=200, user_vlan=20, gemport=2, upstream_traffic_table=8, downstream_traffic_table=9
    )
    onu = OnuProvision(**{**ONU, "services": (*ONU["services"], limited)})
    plan = commands.plan_provision(onu)
    assert list(plan.commands) == [
        "interface gpon 0/1",
        'ont add 0 2 sn-auth "4857544300000003" omci ont-lineprofile-id 10'
        ' ont-srvprofile-id 20 desc "cliente_dos"',
        "quit",
        "service-port vlan 110 gpon 0/1/0 ont 2 gemport 1 multi-service user-vlan 110"
        " tag-transform translate",
        "service-port vlan 200 gpon 0/1/0 ont 2 gemport 2 multi-service user-vlan 20"
        " tag-transform translate inbound traffic-table index 8 outbound traffic-table index 9",
    ]
    assert plan.rollback == (UNDO, "interface gpon 0/1", "ont delete 0 2", "quit")
    assert plan.save == "save"


WAN = PppoeWan(vlan=100, username="clienteficticio1")


def test_pppoe_is_written_like_the_one_in_the_olt() -> None:
    onu = OnuProvision(**{**ONU, "onu_id": 1, "wan": WAN, "lan_ports": 4})
    config = parsers.parse_onu_config(fixture("V100R018/onu_config"), PORT, 1)
    captured = [c for c in config.commands if c.startswith(("ont ", "interface"))][2:]
    # La OLT muestra además el FEC, que ya trae el perfil.
    captured = [c.replace("******", '"******"') for c in captured if not c.startswith("ont fec")]
    assert commands.configure_wan(onu) == captured
    assert config.wan == WAN
    # Después de registrar la ONU y antes de salir de la interfaz.
    assert commands.plan_provision(onu).commands[2:-2] == tuple(captured)


def test_dhcp_plan() -> None:
    onu = OnuProvision(**{**ONU, "wan": DhcpWan(vlan=110), "lan_ports": 1})
    assert commands.configure_wan(onu) == [
        "ont ipconfig 0 2 ip-index 1 dhcp vlan 110 priority 0",
        "ont internet-config 0 2 ip-index 1",
        "ont wan-config 0 2 ip-index 1 profile-id 0",
        "ont policy-route-config 0 2 profile-id 0",
        "ont port route 0 2 eth 1 enable",
    ]


def test_dhcp_config_is_read() -> None:
    lines = [
        ' ont add 0 1 sn-auth "4857544300000002"',
        " ont ipconfig 0 1 ip-index 1 dhcp vlan 110 priority 0",
    ]
    assert parsers.parse_onu_config("\n".join(lines), PORT, 1).wan == DhcpWan(vlan=110)


@pytest.mark.parametrize("username", ["", 'a" password "b', "a b", "a?", "a\n", "a******"])
def test_unsafe_pppoe_users_are_rejected(username: str) -> None:
    with pytest.raises(ValidationError):
        PppoeWan(vlan=100, username=username)


def test_the_password_is_never_recorded() -> None:
    line = 'ont ipconfig 0 2 ip-index 1 pppoe vlan 100 password "******"'
    secret = SecretStr("clave-pppoe")
    answers = {
        # La OLT repite el comando, con o sin error.
        "eco clave-pppoe": "",
        "eco clave-pppoe\n  Failure: motivo clave-pppoe": "Failure: motivo ******",
        "eco clave-pppoe\n  Seguro? (y/n)[n]:": "(y/n)[n]:",
    }
    for answer, recorded in answers.items():
        record: list[tuple[str, str | None]] = []
        driver = HuaweiSmartAxDriver(FakeSession({line: answer}))
        try:
            driver.apply([line], lambda *entry, to=record: to.append(entry), secret)
        except CommandError as exc:
            assert recorded
            assert "clave-pppoe" not in str(exc)
        assert record == [(line, None), (line, recorded)]


def test_removal_plan() -> None:
    plan = commands.plan_removal(OnuRemoval(port=PORT, onu_id=2, serial_number=SERIAL))
    assert plan.commands == (UNDO, "interface gpon 0/1", "ont delete 0 2", "quit")
    assert plan.rollback is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("description", 'x"\nont delete 0 all'),
        ("description", "cliente\n"),
        ("description", 'cliente" omci'),
        ("description", "cliente?"),
        ("description", "cliente\x03"),
        ("description", "a" * 65),
        ("description", ""),
        ("serial_number", '4857544300000003" omci'),
        ("serial_number", "4857544300000003\n"),
        ("line_profile_id", -1),
        ("onu_id", 128),
        ("services", ()),
    ],
)
def test_unsafe_values_are_rejected(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        OnuProvision(**{**ONU, field: value})


def test_removal_is_confirmed_only_for_the_known_question() -> None:
    question = fixture("sintetica/undo_service_port_question").rstrip("\n")
    delete = "ont delete 0 2"
    session = FakeSession({UNDO: question, delete: fixture("sintetica/ont_delete")})
    record = apply(session, UNDO, delete)
    assert session.sent == [UNDO, "y", delete, "<leave>"]
    assert record[0] == (UNDO, None)
    assert record[1] == (UNDO, question)

    session = FakeSession({"save": "  Are you sure? (y/n)[n]:"})
    with pytest.raises(CommandError, match="confirmación inesperada"):
        apply(session, "save")
    assert "y" not in session.sent


def test_nothing_to_undo_is_not_an_error() -> None:
    apply(FakeSession({UNDO: fixture("sintetica/service_port_empty")}), UNDO)


def test_apply_stops_at_the_first_error() -> None:
    session = FakeSession({"interface gpon 0/1": "  Failure: Board type is invalid"})
    with pytest.raises(CommandError, match="Board type"):
        apply(session, "interface gpon 0/1", "ont delete 0 2")
    assert session.sent == ["interface gpon 0/1"]


ADDED = fixture("ntc_templates/ont_add")


@pytest.mark.parametrize(
    ("command", "output", "applied"),
    [
        ('ont add 6 2 sn-auth "X"', ADDED, True),
        # La OLT la registró en otra posición.
        ('ont add 6 3 sn-auth "X"', ADDED, False),
        ('ont add 6 2 sn-auth "X"', ADDED.replace("success: 1", "success: 0"), False),
        ('ont add 6 2 sn-auth "X"', "", False),
        ("ont delete 0 2", fixture("sintetica/ont_delete"), True),
        ("ont delete 0 2", "  Number of ONTs that can be deleted: 1, success: 0", False),
        ("quit", "", True),
    ],
)
def test_unconfirmed_changes(command: str, output: str, applied: bool) -> None:
    assert (parsers.find_unapplied(command, output) is None) is applied


def test_service_ports() -> None:
    output = fixture("ntc_templates/service_port")
    [service] = parsers.parse_service_ports(output, PORT, 0)
    assert service.model_dump() == {"index": 5827, "vlan": 2, "gemport": 1, "user_vlan": 2}
    with pytest.raises(ParseError):
        parsers.parse_service_ports(output, PORT, 1)
    with pytest.raises(ParseError):
        parsers.parse_service_ports(output.replace("Total : 1", "Total : 2"), PORT, 0)
    with pytest.raises(ParseError):
        parsers.parse_service_ports("", PORT, 0)


def test_an_onu_without_services() -> None:
    session = FakeSession(
        {"display service-port port 0/1/0 ont 2": fixture("sintetica/service_port_empty")}
    )
    assert HuaweiSmartAxDriver(session).read_service_ports(PORT, 2) == []


def test_captured_service_ports() -> None:
    [service] = parsers.parse_service_ports(fixture("V100R018/service_port"), PORT, 1)
    assert service.model_dump() == {"index": 201, "vlan": 100, "gemport": 1, "user_vlan": 100}


SERVICE_PORT = (
    "service-port 201 vlan 100 gpon 0/1/0 ont 1 gemport 1 multi-service user-vlan 100"
    " tag-transform translate inbound traffic-table index 16 outbound traffic-table index 17"
)


def test_onu_config_joins_wrapped_lines_and_hides_the_password() -> None:
    config = parsers.parse_onu_config(fixture("V100R018/onu_config"), PORT, 1)
    assert config.service_ports == {201: SERVICE_PORT}
    assert config.commands[:3] == (
        "interface gpon 0/1",
        'ont add 0 1 sn-auth "4857544300000002" omci ont-lineprofile-id 1 ont-srvprofile-id 25'
        ' desc "APELLIDO OTROS, NOMBREUNO_zone_VLAN 110 - PON 0 - Pro_authd_20260101"',
        "ont ipconfig 0 1 ip-index 1 pppoe vlan 100 priority 0 user-account"
        ' username "clienteficticio1" password ******',
    )
    assert len(config.commands) == 12
    assert "ICTICIA" not in str(config)


def test_onu_config_without_wrapped_lines() -> None:
    """Según la terminal, la OLT puede no partir las líneas."""
    port = PonPort(slot=5, port=13)
    config = parsers.parse_onu_config(fixture("V100R018/onu_config_dhcp"), port, 7)
    assert config.service_ports == {
        418: "service-port 418 vlan 123 gpon 0/5/13 ont 7 gemport 1 multi-service user-vlan 123"
        " tag-transform translate inbound traffic-table index 23 outbound traffic-table index 24"
    }
    assert len(config.commands) == 11


def test_our_service_port_is_written_like_the_one_in_the_olt() -> None:
    service = OnuService(
        vlan=100, user_vlan=100, gemport=1, upstream_traffic_table=16, downstream_traffic_table=17
    )
    assert commands.add_service_port(PORT, 1, service) == SERVICE_PORT.replace(" 201", "", 1)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("ont wan-config 0 1", "ont wan-config 0 3"),
        (" ont add 0 1", " algo nuevo 0 1"),
        ("gpon 0/1/0 ont 1 gemport 1", "gpon 0/1/0 ont 5 gemport 1"),
        ("#\nreturn", "cortado\nreturn"),
    ],
)
def test_onu_config_that_is_not_fully_understood_is_an_error(old: str, new: str) -> None:
    output = fixture("V100R018/onu_config")
    assert old in output
    with pytest.raises(ParseError):
        parsers.parse_onu_config(output.replace(old, new), PORT, 1)
