"""Inventario de OLTs."""

from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from olt_api.core.config import Settings
from olt_api.core.security import CredentialCipher

pytestmark = pytest.mark.db

NEW_OLT = {
    "name": "OLT Norte",
    "platform": "huawei_smartax",
    "host": "olt.example",
    "username": "api",
    "password": "otra-clave",
}


def test_the_password_is_stored_encrypted_and_never_returned(
    client: TestClient, olt_id: int, database: psycopg.Connection, settings: Settings
) -> None:
    response = client.get(f"/api/v1/olts/{olt_id}")
    assert response.json()["last_synced_at"] is None
    assert "password" not in response.text
    row = database.execute("SELECT password_encrypted FROM olts").fetchone()
    assert row is not None
    assert "clave-de-la-olt" not in row[0]
    cipher = CredentialCipher(settings.credentials_key)
    assert cipher.decrypt(row[0]) == SecretStr("clave-de-la-olt")


def test_list_is_paginated_by_name(client: TestClient, olt_id: int) -> None:
    client.post("/api/v1/olts", json=NEW_OLT)
    page = client.get("/api/v1/olts", params={"limit": 1, "offset": 1}).json()
    assert [olt["name"] for olt in page["items"]] == ["OLT Norte"]
    assert (page["total"], page["limit"], page["offset"]) == (2, 1, 1)
    assert client.get("/api/v1/olts", params={"limit": 201}).status_code == 422


def test_a_name_cannot_be_repeated(client: TestClient, olt_id: int) -> None:
    created = client.post("/api/v1/olts", json=NEW_OLT)
    assert created.headers["location"] == f"/api/v1/olts/{created.json()['id']}"
    for response in (
        client.post("/api/v1/olts", json=NEW_OLT | {"host": "192.0.2.99"}),
        client.patch(f"/api/v1/olts/{olt_id}", json={"name": "OLT Norte"}),
    ):
        assert response.status_code == 409
        assert response.json()["code"] == "olt_name_taken"


def test_the_same_device_cannot_be_registered_twice(client: TestClient, olt_id: int) -> None:
    response = client.post("/api/v1/olts", json=NEW_OLT | {"host": "192.0.2.10"})
    assert (response.status_code, response.json()["code"]) == (409, "olt_address_taken")


def test_update_changes_only_what_is_sent(
    client: TestClient, olt_id: int, database: psycopg.Connection
) -> None:
    before = database.execute("SELECT password_encrypted FROM olts").fetchone()
    updated = client.patch(f"/api/v1/olts/{olt_id}", json={"host": "192.0.2.11"}).json()
    assert (updated["name"], updated["host"]) == ("OLT Centro", "192.0.2.11")
    assert database.execute("SELECT password_encrypted FROM olts").fetchone() == before
    client.patch(f"/api/v1/olts/{olt_id}", json={"password": "nueva"})
    assert database.execute("SELECT password_encrypted FROM olts").fetchone() != before


@pytest.mark.parametrize(
    "change",
    [
        {"platform": "zte_zxros"},
        {"host": "olt; reboot"},
        {"host": ""},
        {"port": 0},
        {"name": "   "},
        {"password": ""},
        {"write_enabled": True},
    ],
)
def test_invalid_data_is_rejected(client: TestClient, change: dict[str, Any]) -> None:
    response = client.post("/api/v1/olts", json=NEW_OLT | change)
    assert response.status_code == 422
    assert "otra-clave" not in response.text


def test_update_rejects_null(client: TestClient, olt_id: int) -> None:
    assert client.patch(f"/api/v1/olts/{olt_id}", json={"name": None}).status_code == 422


def test_delete_waits_for_active_jobs(
    client: TestClient, olt_id: int, database: psycopg.Connection
) -> None:
    client.post(f"/api/v1/olts/{olt_id}/sync")
    response = client.delete(f"/api/v1/olts/{olt_id}")
    assert (response.status_code, response.json()["code"]) == (409, "olt_has_active_jobs")
    database.execute("UPDATE jobs SET status = 'failed', finished_at = now()")
    assert client.delete(f"/api/v1/olts/{olt_id}").status_code == 204
    assert client.get(f"/api/v1/olts/{olt_id}").status_code == 404


@pytest.mark.parametrize(
    ("method", "path", "code"),
    [
        ("GET", "/olts/99", "olt_not_found"),
        ("DELETE", "/olts/99", "olt_not_found"),
        ("POST", "/olts/99/sync", "olt_not_found"),
        ("GET", "/olts/99/unconfigured-onus", "olt_not_found"),
        ("GET", "/onus/99", "onu_not_found"),
        ("POST", "/onus/99/signal-readings", "onu_not_found"),
        ("GET", "/jobs/99", "job_not_found"),
    ],
)
def test_missing_resources(client: TestClient, method: str, path: str, code: str) -> None:
    response = client.request(method, f"/api/v1{path}")
    assert (response.status_code, response.json()["code"]) == (404, code)
