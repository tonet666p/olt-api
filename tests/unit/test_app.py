import json
import logging
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from olt_api.core.config import Settings
from olt_api.core.errors import ApiError
from olt_api.core.logging import JsonFormatter
from olt_api.main import create_app

ORIGIN = "http://panel.example"


class Credentials(BaseModel):
    password: int


@pytest.fixture
def app() -> FastAPI:
    app = create_app(Settings(_env_file=None, cors_origins=[ORIGIN]))

    @app.get("/test/api-error")
    async def api_error() -> None:
        raise ApiError(HTTPStatus.CONFLICT, "onu_already_exists", "La ONU ya existe.")

    @app.get("/test/crash")
    async def crash() -> None:
        raise RuntimeError("detalle interno")

    @app.post("/test/validation")
    async def validation(body: Credentials) -> None: ...

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_publishes_health(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    assert schema["paths"]["/health"]["get"]["operationId"] == "get_health"


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/no-existe", 404, "not_found"),
        ("/test/api-error", 409, "onu_already_exists"),
        ("/test/crash", 500, "internal_error"),
    ],
)
def test_errors_use_problem_json(client: TestClient, path: str, status: int, code: str) -> None:
    response = client.get(path)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == code
    assert "detalle interno" not in response.text


def test_validation_error_names_the_field_without_echoing_the_value(client: TestClient) -> None:
    response = client.post("/test/validation", json={"password": "secreto-olt"})
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert response.json()["errors"][0]["field"] == "body.password"
    assert "secreto-olt" not in response.text


@pytest.mark.parametrize(("origin", "allowed"), [(ORIGIN, ORIGIN), ("http://otro.example", None)])
def test_cors_only_allows_listed_origins(
    client: TestClient, origin: str, allowed: str | None
) -> None:
    response = client.get("/health", headers={"Origin": origin})
    assert response.headers.get("access-control-allow-origin") == allowed


def test_settings_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLT_API_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("OLT_API_CORS_ORIGINS", f'["{ORIGIN}"]')
    settings = Settings(_env_file=None)
    assert settings.log_level == "DEBUG"
    assert settings.cors_origins == [ORIGIN]


def test_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLT_API_LOG_LEVEL", "RUIDOSO")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_log_is_json_with_context() -> None:
    record = logging.makeLogRecord({"msg": "Señal leída", "levelname": "INFO", "olt_id": 7})
    entry = json.loads(JsonFormatter().format(record))
    assert entry["message"] == "Señal leída"
    assert entry["olt_id"] == 7
    assert "job_id" not in entry
