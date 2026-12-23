"""API y worker reales sobre PostgreSQL. Solo la OLT es falsa."""

import asyncio
from collections.abc import Callable, Iterator

import pytest
from accounts import PASSWORD, log_in
from fake_olt import FakeOlt
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from olt_api import worker
from olt_api.core.config import Settings
from olt_api.core.security import CredentialCipher
from olt_api.db.engine import create_engine
from olt_api.jobs.queue import create_queue_app
from olt_api.jobs.tasks import fail_lost_jobs
from olt_api.main import create_app
from olt_api.services.execution import WorkerContext


@pytest.fixture
def client(settings: Settings, admin_headers: dict[str, str]) -> Iterator[TestClient]:
    """Con la sesión de un administrador."""
    with TestClient(create_app(settings), headers=admin_headers) as client:
        yield client


@pytest.fixture
def headers_for(client: TestClient) -> Callable[[str], dict[str, str]]:
    """Crea un usuario con ese rol, y ese mismo nombre, y devuelve sus cabeceras."""

    def headers_for(role: str) -> dict[str, str]:
        user = {"username": role, "role": role, "password": PASSWORD}
        assert client.post("/api/v1/users", json=user).status_code == 201
        return log_in(client, role)

    return headers_for


@pytest.fixture
def olt() -> FakeOlt:
    return FakeOlt()


@pytest.fixture
def work(settings: Settings, olt: FakeOlt, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Hace que el worker atienda todo lo encolado."""
    monkeypatch.setattr(worker, "create_access", lambda _: (olt, olt))
    return lambda: asyncio.run(worker.run_worker(settings, wait=False))


@pytest.fixture
def olt_id(client: TestClient) -> int:
    response = client.post(
        "/api/v1/olts",
        json={
            "name": "OLT Centro",
            "platform": "huawei_smartax",
            "host": "192.0.2.10",
            "username": "api",
            "password": "clave-de-la-olt",
        },
    )
    assert response.status_code == 201, response.text
    created: int = response.json()["id"]
    return created


@pytest.fixture
def clean_lost_jobs(settings: Settings, olt: FakeOlt) -> Callable[[], None]:
    """Ejecuta la limpieza periódica de trabajos que quedaron a medias."""

    async def clean() -> None:
        engine = create_engine(settings.database_url)
        app = create_queue_app(settings.database_url)
        async with app.open_async():
            cipher = CredentialCipher(settings.credentials_key)
            await fail_lost_jobs(app, WorkerContext(async_sessionmaker(engine), olt, olt, cipher))
        await engine.dispose()

    return lambda: asyncio.run(clean())
