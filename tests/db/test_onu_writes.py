"""Alta y baja: de la petición a la OLT, con verificación, reversión y resultado incierto."""

from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fake_olt import PORT, FakeOlt, make_onu
from fastapi.testclient import TestClient

from olt_api.drivers.base import CommandError, OltUnreachableError, ParseError
from olt_api.jobs import queue

pytestmark = pytest.mark.db

Work = Callable[[], None]
A, B, C = "4857544300000001", "4857544300000002", "4857544300000003"
KEY = {"Idempotency-Key": "clave-1"}
LOST = OltUnreachableError("No hay respuesta de la OLT.")


@pytest.fixture
def body(client: TestClient, olt: FakeOlt, olt_id: int, work: Work) -> dict[str, Any]:
    """OLT con escritura habilitada, A registrada con dos servicios y C sin autorizar."""
    client.patch(f"/api/v1/olts/{olt_id}", json={"write_enabled": True})
    olt.onus[PORT] = [make_onu(A, 0), make_onu(B, 2)]
    for index, vlan in ((7, 100), (9, 200)):
        olt.services[index] = (
            PORT,
            0,
            f"service-port {index} vlan {vlan} gpon 0/1/0 ont 0 gemport 1 user-vlan {vlan}",
        )
    olt.detect(C)
    client.post(f"/api/v1/olts/{olt_id}/sync")
    work()
    return {
        "olt_id": olt_id,
        "serial_number": C,
        "description": "cliente nuevo",
        "line_profile_id": 10,
        "service_profile_id": 10,
        "services": [{"vlan": 110, "gemport": 1}],
    }


def find(client: TestClient, serial: str) -> dict[str, Any] | None:
    items: list[dict[str, Any]] = client.get("/api/v1/onus", params={"search": serial}).json()[
        "items"
    ]
    return items[0] if items else None


def create(client: TestClient, work: Work, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post("/api/v1/onus", json=body, headers=KEY)
    assert response.status_code == 202, response.text
    work()
    job: dict[str, Any] = client.get(response.headers["location"]).json()
    return job


def remove(client: TestClient, work: Work, serial: str = A) -> dict[str, Any]:
    onu = find(client, serial)
    assert onu is not None
    response = client.delete(f"/api/v1/onus/{onu['id']}")
    assert response.status_code == 202, response.text
    work()
    job: dict[str, Any] = client.get(response.headers["location"]).json()
    return job


def last_event(client: TestClient) -> dict[str, Any]:
    event: dict[str, Any] = client.get("/api/v1/audit-events").json()["items"][0]
    return event


def test_writes_are_disabled_by_default(client: TestClient, olt: FakeOlt, olt_id: int) -> None:
    assert client.get(f"/api/v1/olts/{olt_id}").json()["write_enabled"] is False
    body = {
        "olt_id": olt_id,
        "serial_number": C,
        "description": "x",
        "line_profile_id": 1,
        "service_profile_id": 1,
        "services": [{"vlan": 110, "gemport": 1}],
    }
    for params in ({}, {"dry_run": True}):
        response = client.post("/api/v1/onus", json=body, headers=KEY, params=params)
        assert (response.status_code, response.json()["code"]) == (409, "write_disabled")


def test_dry_run_sends_and_queues_nothing(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    sessions = olt.sessions
    response = client.post("/api/v1/onus", json=body, params={"dry_run": True})
    assert response.status_code == 200
    plan = response.json()
    # 0 y 2 están ocupadas.
    assert plan["commands"][1].startswith(f'ont add 0 1 sn-auth "{C}"')
    assert plan["commands"][-1] == "save"
    assert "ont delete 0 1" in plan["rollback"]

    onu = find(client, A)
    assert onu
    response = client.delete(f"/api/v1/onus/{onu['id']}", params={"dry_run": True})
    assert response.status_code == 200
    assert response.json() == {
        "commands": [
            "undo service-port port 0/1/0 ont 0",
            "interface gpon 0/1",
            "ont delete 0 0",
            "quit",
            "save",
        ],
        "rollback": None,
    }
    work()
    assert (olt.sessions, olt.written) == (sessions, [])


def test_create(client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]) -> None:
    preview = client.post("/api/v1/onus", json=body, params={"dry_run": True}).json()
    job = create(client, work, body)
    assert (job["status"], job["kind"], job["warnings"]) == ("succeeded", "create_onu", [])
    assert olt.written == preview["commands"]
    onu = find(client, C)
    assert onu and (onu["id"], onu["onu_id"]) == (job["onu_id"], 1)
    pending = client.get(f"/api/v1/olts/{body['olt_id']}/unconfigured-onus").json()
    assert pending["total"] == 0

    event = last_event(client)
    assert (event["action"], event["result"], event["onu_id"]) == (
        "onu_create",
        "succeeded",
        onu["id"],
    )
    assert [entry["command"] for entry in event["transcript"]] == olt.written
    assert event["details"]["position"] == "0/1/0/1"


PASSWORD = "clave-pppoe-1"  # noqa: S105
PPPOE = {"mode": "pppoe", "username": "cliente1", "password": PASSWORD}


@pytest.mark.parametrize("fails", [False, True])
def test_create_with_pppoe_never_shows_the_password(
    client: TestClient,
    olt: FakeOlt,
    work: Work,
    body: dict[str, Any],
    database: psycopg.Connection,
    capfd: pytest.CaptureFixture[str],
    fails: bool,
) -> None:
    body["wan"] = PPPOE
    preview = client.post("/api/v1/onus", json=body, params={"dry_run": True})
    assert 'pppoe vlan 110 priority 0 user-account username "cliente1"' in str(preview.json())
    response = client.post("/api/v1/onus", json=body, headers=KEY)
    # Mientras espera, solo está cifrada.
    stored = "SELECT secret_encrypted, jobs::text FROM jobs ORDER BY id DESC LIMIT 1"
    row = database.execute(stored).fetchone()
    assert row and row[0] and PASSWORD not in row[1]

    if fails:
        olt.write_errors["service-port vlan"] = CommandError("service-port", "Failure: motivo")
    received = []
    olt.before_write = lambda: received.append(olt.secret)
    work()
    assert [secret and secret.get_secret_value() for secret in received] == [PASSWORD]
    job = client.get(response.headers["location"]).json()
    assert job["status"] == ("failed" if fails else "succeeded")

    row = database.execute(stored).fetchone()
    assert row and row[0] is None
    shown = f"{preview.text}{response.text}{job}{last_event(client)}{row}{capfd.readouterr()}"
    assert PASSWORD not in shown
    assert "******" in shown


def test_create_with_dhcp(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    job = create(client, work, {**body, "wan": {"mode": "dhcp", "lan_ports": 1}})
    assert job["status"] == "succeeded"
    assert "ont ipconfig 0 1 ip-index 1 dhcp vlan 110 priority 0" in olt.written
    assert sum(command.startswith("ont port route") for command in olt.written) == 1


def test_a_connection_that_does_not_show_up_is_rolled_back(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.ignored = ("ont ipconfig",)
    job = create(client, work, {**body, "wan": {"mode": "dhcp"}})
    assert (job["status"], job["error_code"]) == ("failed", "verification_failed")


@pytest.mark.parametrize(
    "wan",
    [
        {**PPPOE, "password": 'x" clave-pppoe-1'},
        {**PPPOE, "password": "clave-pppoe-1\n"},
        {**PPPOE, "vlan": 999},
        {"mode": "pppoe", "username": "cliente1"},
        {**PPPOE, "mode": "dhcp"},
        {"mode": "static"},
    ],
)
def test_invalid_connections(client: TestClient, body: dict[str, Any], wan: Any) -> None:
    response = client.post("/api/v1/onus", json={**body, "wan": wan}, headers=KEY)
    assert (response.status_code, response.json()["code"]) == (422, "validation_error")
    assert PASSWORD not in response.text


def test_a_double_click_creates_one_onu(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    job = create(client, work, body)
    again = client.post("/api/v1/onus", json=body, headers=KEY)
    assert (again.status_code, again.json()["id"]) == (202, job["id"])
    other = client.post("/api/v1/onus", json={**body, "description": "otro"}, headers=KEY)
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_key_reused")
    missing = client.post("/api/v1/onus", json=body)
    assert (missing.status_code, missing.json()["code"]) == (422, "idempotency_key_required")
    assert sum(command.startswith("ont add") for command in olt.written) == 1


def test_two_waiting_creations_get_different_positions(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    other = "4857544300000004"
    olt.detect(other)
    pending = olt.unconfigured
    assert isinstance(pending, list)
    olt.detect(C)
    assert isinstance(olt.unconfigured, list)
    olt.unconfigured += pending
    client.post(f"/api/v1/olts/{body['olt_id']}/sync")
    work()
    first = client.post("/api/v1/onus", json=body, headers=KEY)
    repeated = client.post("/api/v1/onus", json=body, headers={"Idempotency-Key": "clave-2"})
    assert repeated.json()["code"] == "onu_write_in_progress"
    second = client.post(
        "/api/v1/onus",
        json={**body, "serial_number": other},
        headers={"Idempotency-Key": "clave-3"},
    )
    assert (first.status_code, second.status_code) == (202, 202)
    # El segundo espera el bloqueo del primero, y este worker termina al quedarse sin turno.
    work()
    work()
    positions = [onu and onu["onu_id"] for onu in (find(client, C), find(client, other))]
    assert positions == [1, 3]


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"serial_number": A}, 409, "onu_already_exists"),
        ({"serial_number": "4857544300000009"}, 409, "onu_not_detected"),
        ({"olt_id": 99}, 404, "olt_not_found"),
        ({"description": 'x"\nont delete 0 all'}, 422, "validation_error"),
        ({"services": [{"vlan": 110, "gemport": 1}] * 2}, 422, "validation_error"),
    ],
)
def test_invalid_requests(
    client: TestClient, body: dict[str, Any], change: dict[str, Any], status: int, code: str
) -> None:
    response = client.post("/api/v1/onus", json={**body, **change}, headers=KEY)
    assert (response.status_code, response.json()["code"]) == (status, code)


def test_only_operators_can_write(
    client: TestClient, body: dict[str, Any], headers_for: Callable[[str], dict[str, str]]
) -> None:
    viewer, operator = headers_for("viewer"), headers_for("operator")
    for headers, status in ((viewer, 403), (operator, 200)):
        params = {"dry_run": True}
        response = client.post("/api/v1/onus", json=body, headers=headers, params=params)
        assert response.status_code == status
    assert client.delete("/api/v1/onus/1", headers=viewer).status_code == 403
    url = f"/api/v1/olts/{body['olt_id']}"
    response = client.patch(url, headers=operator, json={"write_enabled": True})
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("onus", "detected", "code"),
    [
        ([make_onu(A, 0), make_onu(B, 1)], True, "onu_position_taken"),
        ([make_onu(C, 5)], True, "onu_already_exists"),
        ([], False, "onu_not_detected"),
    ],
)
def test_create_aborts_if_the_olt_changed(
    client: TestClient,
    olt: FakeOlt,
    work: Work,
    body: dict[str, Any],
    onus: list[Any],
    detected: bool,
    code: str,
) -> None:
    olt.onus[PORT] = onus
    if not detected:
        olt.unconfigured = []
    job = create(client, work, body)
    assert (job["status"], job["error_code"], olt.written) == ("failed", code, [])


def test_writes_disabled_while_waiting(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    response = client.post("/api/v1/onus", json=body, headers=KEY)
    client.patch(f"/api/v1/olts/{body['olt_id']}", json={"write_enabled": False})
    work()
    job = client.get(response.headers["location"]).json()
    assert (job["status"], job["error_code"], olt.written) == ("failed", "write_disabled", [])


def test_a_rejected_creation_is_rolled_back(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.write_errors["service-port vlan"] = CommandError("service-port", "Failure: motivo")
    sessions = olt.sessions
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("failed", "olt_command_rejected")
    assert "quedó como estaba" in job["error_detail"]
    assert olt.written[-4:] == [
        "undo service-port port 0/1/0 ont 1",
        "interface gpon 0/1",
        "ont delete 0 1",
        "quit",
    ]
    assert "save" not in olt.written
    # El rollback usa otra sesión.
    assert olt.sessions == sessions + 2
    assert find(client, C) is None
    assert last_event(client)["details"]["rollback"] == "succeeded"


def test_rollback_never_deletes_another_onu(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    """Otro sistema ocupó la posición entre la comprobación y el alta."""
    intruder = make_onu("4857544300000008", 1)
    olt.before_write = lambda: olt.onus.update({PORT: [make_onu(A, 0), intruder]})
    olt.write_errors["ont add"] = CommandError("ont add", "Failure: The ONT ID has already existed")
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("failed", "olt_command_rejected")
    assert not any("delete" in command or "undo" in command for command in olt.written)
    assert intruder in olt.read_onus(PORT)


def test_a_change_that_does_not_show_up_is_rolled_back(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.ignored = ("service-port vlan",)
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("failed", "verification_failed")
    assert find(client, C) is None
    assert "save" not in olt.written


def test_a_failed_rollback_is_unknown(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.write_errors["service-port vlan"] = CommandError("service-port", "Failure: motivo")
    olt.write_errors["ont delete"] = CommandError("ont delete", "Failure: motivo")
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("unknown", "rollback_failed")
    # Queda a la vista para poder darla de baja.
    onu = find(client, C)
    assert onu and onu["id"] == job["onu_id"]


@pytest.mark.parametrize("applied", [True, False])
def test_a_lost_connection_is_unknown_and_never_retried(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any], applied: bool
) -> None:
    olt.write_errors["ont add"] = LOST
    olt.applied = applied
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("unknown", "olt_state_unknown")
    assert olt.written[-1].startswith("ont add")
    assert len(olt.written) == 2
    assert (find(client, C) is not None) is applied
    event = last_event(client)
    assert event["result"] == "unknown"
    assert event["transcript"][-1]["output"] is None


def test_an_unreachable_olt_before_writing_is_a_plain_failure(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.connection_error = LOST
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("failed", "olt_unreachable")


def test_an_unsaved_change_is_a_warning(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.write_errors["save"] = LOST
    job = create(client, work, body)
    assert job["status"] == "succeeded"
    assert [warning["code"] for warning in job["warnings"]] == ["configuration_not_saved"]


def test_delete(client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]) -> None:
    job = remove(client, work)
    assert (job["status"], job["kind"]) == ("succeeded", "delete_onu")
    assert find(client, A) is None
    assert find(client, B) is not None
    assert (olt.services, olt.written[-1]) == ({}, "save")
    # Con esto se puede reponer a mano.
    assert len(last_event(client)["details"]["previous_config"]) == 3


def test_a_second_click_reuses_the_waiting_removal(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    onu = find(client, A)
    assert onu
    first, second = (client.delete(f"/api/v1/onus/{onu['id']}") for _ in range(2))
    assert first.json()["id"] == second.json()["id"]
    work()
    assert client.delete(f"/api/v1/onus/{onu['id']}").json()["code"] == "onu_not_found"


def test_a_rejected_removal_restores_the_services(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    before = dict(olt.services)
    olt.write_errors["ont delete"] = CommandError("ont delete", "Failure: motivo")
    job = remove(client, work)
    assert (job["status"], job["error_code"]) == ("failed", "olt_command_rejected")
    assert olt.services == before
    assert find(client, A) is not None


def test_removal_aborts_if_another_onu_took_the_position(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.onus[PORT] = [make_onu(B, 0), make_onu(A, 2)]
    job = remove(client, work)
    assert (job["status"], job["error_code"], olt.written) == ("failed", "onu_moved", [])


def test_nothing_is_removed_without_a_full_backup(
    client: TestClient,
    olt: FakeOlt,
    work: Work,
    body: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> None:
        raise ParseError("Formato inesperado.", "")

    monkeypatch.setattr(olt, "read_onu_config", fail)
    job = remove(client, work)
    assert (job["status"], job["error_code"]) == ("failed", "olt_output_unexpected")
    assert olt.written == []


def test_the_key_can_be_used_again_if_the_queue_failed(
    client: TestClient, work: Work, body: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> int:
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(queue.ProcrastinateQueue, "enqueue", fail)
        response = client.post("/api/v1/onus", json=body, headers=KEY)
    assert (response.status_code, response.json()["code"]) == (503, "queue_unavailable")
    assert create(client, work, body)["status"] == "succeeded"


def test_an_unexpected_failure_while_writing_is_unknown(
    client: TestClient, olt: FakeOlt, work: Work, body: dict[str, Any]
) -> None:
    olt.write_errors["ont add"] = RuntimeError("detalle interno")  # type: ignore[assignment]
    job = create(client, work, body)
    assert (job["status"], job["error_code"]) == ("unknown", "internal_error")


@pytest.mark.parametrize(("status", "expected"), [("running", "unknown"), ("queued", "failed")])
def test_a_lost_worker(
    client: TestClient,
    body: dict[str, Any],
    database: psycopg.Connection,
    clean_lost_jobs: Callable[[], None],
    status: str,
    expected: str,
) -> None:
    response = client.post("/api/v1/onus", json=body, headers=KEY)
    database.execute(
        "WITH dead AS (INSERT INTO procrastinate_workers (last_heartbeat)"
        " VALUES (now() - interval '1 hour') RETURNING id)"
        " UPDATE procrastinate_jobs SET status = 'doing', worker_id = (SELECT id FROM dead)"
    )
    database.execute("UPDATE jobs SET status = %s WHERE id = %s", (status, response.json()["id"]))
    clean_lost_jobs()
    job = client.get(response.headers["location"]).json()
    assert (job["status"], job["error_code"]) == (expected, "worker_lost")
