"""Auditoría: quién hizo qué, con qué comandos y cómo terminó."""

from collections.abc import Callable
from typing import Any

import pytest
from accounts import PASSWORD
from fake_olt import FakeOlt
from fastapi.testclient import TestClient

from olt_api.drivers.base import OltUnreachableError
from olt_api.jobs import queue

pytestmark = pytest.mark.db


def events(client: TestClient, **params: str | int) -> list[dict[str, Any]]:
    page = client.get("/api/v1/audit-events", params=params).json()
    assert page["total"] == len(page["items"])
    items: list[dict[str, Any]] = page["items"]
    return items


def test_inventory_changes_are_recorded_without_passwords(client: TestClient, olt_id: int) -> None:
    client.patch(f"/api/v1/olts/{olt_id}", json={"host": "192.0.2.11", "password": "otra-clave"})
    client.delete(f"/api/v1/olts/{olt_id}")
    # Siguen ahí aunque la OLT ya no exista.
    deleted, updated, created = events(client, olt_id=olt_id)
    assert [e["action"] for e in (created, updated, deleted)] == [
        "olt_create",
        "olt_update",
        "olt_delete",
    ]
    assert (created["user_id"], created["username"], created["result"]) == (1, "admin", "succeeded")
    assert created["source_ip"] == "testclient"
    assert updated["details"] == {"host": "192.0.2.11", "password_changed": True}
    assert deleted["details"] == {"name": "OLT Centro", "host": "192.0.2.11"}
    text = client.get("/api/v1/audit-events").text
    assert "clave-de-la-olt" not in text
    assert "otra-clave" not in text


def test_a_rejected_change_is_not_recorded(client: TestClient, olt_id: int) -> None:
    olt = {"name": "OLT Centro", "platform": "huawei_smartax", "host": "192.0.2.12"}
    response = client.post("/api/v1/olts", json=olt | {"username": "api", "password": "x"})
    assert response.status_code == 409
    assert len(events(client, action="olt_create")) == 1


@pytest.mark.parametrize("fails", [False, True])
def test_a_job_completes_the_event_of_everyone_who_asked_for_it(
    client: TestClient,
    olt: FakeOlt,
    olt_id: int,
    work: Callable[[], None],
    headers_for: Callable[[str], dict[str, str]],
    fails: bool,
) -> None:
    if fails:
        olt.connection_error = OltUnreachableError("No hay respuesta de la OLT.")
    client.post(f"/api/v1/olts/{olt_id}/sync")
    client.post(f"/api/v1/olts/{olt_id}/sync", headers=headers_for("operator"))
    pending = events(client, action="olt_sync")
    assert [(e["username"], e["result"], e["commands"]) for e in pending] == [
        ("operator", "pending", None),
        ("admin", "pending", None),
    ]
    work()
    for event in events(client, action="olt_sync"):
        assert (event["olt_id"], event["job_id"]) == (olt_id, 1)
        assert event["commands"] == ["display version"]
        assert (event["result"], event["error_code"]) == (
            ("failed", "olt_unreachable") if fails else ("succeeded", None)
        )


def test_a_job_that_was_not_queued_is_recorded_as_failed(
    client: TestClient, olt_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> int:
        raise ConnectionError

    monkeypatch.setattr(queue.ProcrastinateQueue, "enqueue", fail)
    client.post(f"/api/v1/olts/{olt_id}/sync")
    (event,) = events(client, action="olt_sync")
    assert (event["result"], event["error_code"]) == ("failed", "queue_unavailable")
    assert event["commands"] is None


def test_logins_and_account_changes_are_recorded(
    client: TestClient, headers_for: Callable[[str], dict[str, str]]
) -> None:
    headers = headers_for("viewer")
    for username in ("viewer", "nadie", "mi clave secreta"):
        client.post("/api/v1/auth/token", data={"username": username, "password": "equivocada"})
    new = {"current_password": PASSWORD, "new_password": "otra-clave-larga"}
    client.put("/api/v1/users/me/password", json=new, headers=headers)
    client.patch("/api/v1/users/2", json={"role": "operator", "password": "clave-restablecida"})

    # Lo que no puede ser un nombre de usuario no se guarda: podría ser una contraseña.
    assert [(e["username"], e["user_id"], e["result"]) for e in events(client, action="login")] == [
        ("nadie", None, "failed"),
        ("viewer", 2, "failed"),
        ("viewer", 2, "succeeded"),
    ]
    assert events(client, action="password_change", user_id=2)[0]["result"] == "succeeded"
    assert events(client, action="user_update")[0]["details"] == {
        "user_id": 2,
        "username": "viewer",
        "role": "operator",
        "password_changed": True,
    }
    # El primero lo creó la consola del servidor.
    created = events(client, action="user_create")
    assert [(e["username"], e["details"]["username"]) for e in created] == [
        ("admin", "viewer"),
        (None, "admin"),
    ]
    text = client.get("/api/v1/audit-events").text
    assert not [s for s in (PASSWORD, "otra-clave-larga", "restablecida", "argon2") if s in text]


def test_events_can_be_filtered_by_date(client: TestClient, olt_id: int) -> None:
    (event,) = events(client, action="olt_create")
    moment = event["created_at"]
    assert event in events(client, since=moment)
    assert event not in events(client, until=moment)
    response = client.get("/api/v1/audit-events", params={"since": "2026-12-22T10:00:00"})
    assert response.status_code == 422
