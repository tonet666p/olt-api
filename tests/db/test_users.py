"""Inicio de sesión, permisos y administración de usuarios."""

import asyncio
from collections.abc import Callable

import psycopg
import pytest
from accounts import PASSWORD, log_in
from fastapi.testclient import TestClient
from pydantic import SecretStr

from olt_api.core.config import Settings
from olt_api.create_admin import create_admin
from olt_api.schemas.users import UserCreate
from olt_api.services.auth import MAX_FAILURES

pytestmark = pytest.mark.db

HeadersFor = Callable[[str], dict[str, str]]
API = "/api/v1"
ANONYMOUS = {"Authorization": ""}

# Rol mínimo de cada ruta. Las que piden un recurso usan uno que no existe: con permiso dan 404.
ROUTES = [
    ("GET", "/olts", "viewer"),
    ("GET", "/olts/99", "viewer"),
    ("GET", "/olts/99/unconfigured-onus", "viewer"),
    ("GET", "/onus", "viewer"),
    ("GET", "/onus/99", "viewer"),
    ("GET", "/jobs/99", "viewer"),
    ("GET", "/users/me", "viewer"),
    ("PUT", "/users/me/password", "viewer"),
    ("POST", "/olts/99/sync", "operator"),
    ("POST", "/onus/99/signal-readings", "operator"),
    ("POST", "/onus", "operator"),
    ("DELETE", "/onus/99", "operator"),
    ("POST", "/olts", "admin"),
    ("PATCH", "/olts/99", "admin"),
    ("DELETE", "/olts/99", "admin"),
    ("GET", "/users", "admin"),
    ("POST", "/users", "admin"),
    ("GET", "/users/99", "admin"),
    ("PATCH", "/users/99", "admin"),
    ("GET", "/audit-events", "admin"),
]


def try_log_in(client: TestClient, username: str, password: str) -> tuple[int, str | None]:
    data = {"username": username, "password": password}
    response = client.post(f"{API}/auth/token", data=data)
    return response.status_code, response.json().get("code")


def test_each_role_reaches_only_its_routes(client: TestClient, headers_for: HeadersFor) -> None:
    documented = {
        (method.upper(), path.removeprefix(API))
        for path, methods in client.get("/openapi.json").json()["paths"].items()
        for method in methods
    }
    tested = {(method, path.replace("/99", "/{id}")) for method, path, _ in ROUTES}
    normalized = {
        (method, "/".join("{id}" if part.startswith("{") else part for part in path.split("/")))
        for method, path in documented
    }
    assert normalized - {("GET", "/health"), ("POST", "/auth/token")} == tested

    roles = ["viewer", "operator", "admin"]
    # El administrador de las pruebas ya se llama "admin".
    headers = {"viewer": headers_for("viewer"), "operator": headers_for("operator"), "admin": {}}
    for method, path, minimum in ROUTES:
        response = client.request(method, API + path, headers=ANONYMOUS)
        assert (response.status_code, response.json()["code"]) == (401, "not_authenticated")
        assert response.headers["www-authenticate"] == "Bearer"
        for role in roles:
            response = client.request(method, API + path, headers=headers[role])
            if roles.index(role) < roles.index(minimum):
                assert response.status_code == 403, (method, path, role)
                assert response.json()["code"] == "insufficient_role"
            else:
                # 422: tiene permiso, pero no se envió el cuerpo.
                assert response.status_code in {200, 404, 422}, (method, path, role)


def test_login_returns_a_token_for_the_account(client: TestClient, headers_for: HeadersFor) -> None:
    headers_for("operator")
    response = client.post(
        f"{API}/auth/token", data={"username": " OPERATOR ", "password": PASSWORD}
    ).json()
    assert (response["token_type"], response["expires_in"]) == ("bearer", 3600)
    me = client.get(
        f"{API}/users/me", headers={"Authorization": f"Bearer {response['access_token']}"}
    )
    assert (me.json()["username"], me.json()["role"]) == ("operator", "operator")
    assert "password" not in me.text


@pytest.mark.parametrize("username", ["admin", "nadie", "con espacio", "nulo\x00"])
def test_a_failed_login_does_not_say_what_was_wrong(client: TestClient, username: str) -> None:
    assert try_log_in(client, username, "equivocada") == (401, "invalid_credentials")


def test_too_many_failures_block_only_that_account_for_a_while(
    client: TestClient, headers_for: HeadersFor, database: psycopg.Connection
) -> None:
    headers_for("operator")
    for _ in range(MAX_FAILURES):
        assert try_log_in(client, "operator", "equivocada")[0] == 401
    # Ni siquiera con la contraseña correcta.
    data = {"username": "operator", "password": PASSWORD}
    blocked = client.post(f"{API}/auth/token", data=data)
    assert (blocked.status_code, blocked.json()["code"]) == (429, "too_many_attempts")
    assert 0 < int(blocked.headers["retry-after"]) <= 900
    log_in(client, "admin", "clave-del-administrador")
    database.execute("UPDATE audit_events SET created_at = created_at - interval '16 minutes'")
    log_in(client, "operator")


def test_role_and_status_changes_apply_to_open_sessions(
    client: TestClient, headers_for: HeadersFor
) -> None:
    headers = headers_for("operator")
    user_url = f"{API}/users/{client.get(f'{API}/users/me', headers=headers).json()['id']}"
    assert client.get(f"{API}/users", headers=headers).status_code == 403
    client.patch(user_url, json={"role": "admin"})
    assert client.get(f"{API}/users", headers=headers).status_code == 200
    assert client.patch(user_url, json={"is_active": False}).json()["is_active"] is False
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    assert try_log_in(client, "operator", PASSWORD) == (401, "invalid_credentials")
    # Al reactivarla, las sesiones de antes siguen cerradas.
    client.patch(user_url, json={"is_active": True})
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    log_in(client, "operator")


def test_changing_my_password_closes_my_other_sessions(
    client: TestClient, headers_for: HeadersFor
) -> None:
    headers = headers_for("viewer")
    url = f"{API}/users/me/password"
    wrong = {"current_password": "equivocada", "new_password": "otra-clave-larga"}
    response = client.put(url, json=wrong, headers=headers)
    assert (response.status_code, response.json()["code"]) == (403, "current_password_invalid")
    changed = client.put(url, json=wrong | {"current_password": PASSWORD}, headers=headers)
    assert changed.status_code == 200
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert client.get(f"{API}/users/me", headers=fresh).status_code == 200
    assert try_log_in(client, "viewer", PASSWORD)[0] == 401
    log_in(client, "viewer", "otra-clave-larga")


def test_an_admin_can_reset_a_password(client: TestClient, headers_for: HeadersFor) -> None:
    headers = headers_for("viewer")
    client.patch(f"{API}/users/2", json={"password": "clave-restablecida"})
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    log_in(client, "viewer", "clave-restablecida")


def test_the_last_active_admin_cannot_be_removed(client: TestClient) -> None:
    for change in ({"role": "viewer"}, {"is_active": False}):
        response = client.patch(f"{API}/users/1", json=change)
        assert (response.status_code, response.json()["code"]) == (409, "last_admin")
    assert client.get(f"{API}/users/me").json()["role"] == "admin"
    other = {"username": "otro", "role": "admin", "password": PASSWORD}
    client.post(f"{API}/users", json=other)
    assert client.patch(f"{API}/users/1", json={"role": "viewer"}).status_code == 200


def test_user_validation(client: TestClient) -> None:
    user = {"username": "Ana", "role": "viewer", "password": PASSWORD}
    created = client.post(f"{API}/users", json=user)
    assert created.headers["location"] == f"{API}/users/{created.json()['id']}"
    repeated = client.post(f"{API}/users", json=user | {"username": "ANA"})
    assert (repeated.status_code, repeated.json()["code"]) == (409, "username_taken")
    for change in ({"password": "corta"}, {"role": "root"}, {"is_active": True}):
        response = client.post(f"{API}/users", json=user | change)
        assert response.status_code == 422
        assert "corta" not in response.text
    assert client.patch(f"{API}/users/1", json={"role": None}).status_code == 422
    assert [u["username"] for u in client.get(f"{API}/users").json()["items"]] == ["admin", "ana"]


def test_the_console_restores_a_lost_admin(client: TestClient, settings: Settings) -> None:
    data = UserCreate(username="admin", role="admin", password=SecretStr("clave-recuperada"))
    assert asyncio.run(create_admin(settings, data)) is False
    assert client.get(f"{API}/users/me").status_code == 401
    log_in(client, "admin", "clave-recuperada")
