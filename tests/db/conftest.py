"""API y worker reales sobre PostgreSQL. Solo la OLT es falsa."""

import asyncio
from collections.abc import Callable, Iterator

import psycopg
import pytest
from fake_olt import FakeOlt
from fastapi.testclient import TestClient

from olt_api import worker
from olt_api.core.config import Settings
from olt_api.main import create_app


@pytest.fixture
def client(settings: Settings, database: psycopg.Connection) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def olt() -> FakeOlt:
    return FakeOlt()


@pytest.fixture
def work(settings: Settings, olt: FakeOlt, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Hace que el worker atienda todo lo encolado."""
    monkeypatch.setattr(worker, "create_reader", lambda _: olt)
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
