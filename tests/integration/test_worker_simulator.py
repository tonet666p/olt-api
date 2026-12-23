"""API, cola, worker, Netmiko y PostgreSQL reales contra olt-sim. Requiere también la base."""

import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from olt_api.core.config import Settings
from olt_api.main import create_app
from olt_api.worker import run_worker

pytestmark = [pytest.mark.sim, pytest.mark.db]


@pytest.fixture
def lab(settings: Settings) -> Settings:
    return settings.model_copy(update={"ssh_strict": False})


@pytest.fixture
def client(lab: Settings, admin_headers: dict[str, str]) -> Iterator[TestClient]:
    with TestClient(create_app(lab), headers=admin_headers) as client:
        yield client


def test_sync_and_measure_a_simulated_olt(client: TestClient, lab: Settings) -> None:
    olt = client.post(
        "/api/v1/olts",
        json={
            "name": "Laboratorio",
            "platform": "huawei_smartax",
            "host": "127.0.0.1",
            "port": 6000,
            "username": "admin",
            "password": "admin",
        },
    ).json()
    sync = client.post(f"/api/v1/olts/{olt['id']}/sync")
    asyncio.run(run_worker(lab, wait=False))
    job = client.get(sync.headers["location"]).json()
    assert job["status"] == "succeeded", job
    # El simulador conoce 0/1/0 y 0/1/12, que está vacío, y toma 0/1/1 como abreviatura
    # de 0/1/12. Los otros 45 puertos de las tres tarjetas dan aviso.
    targets = {warning["target"] for warning in job["warnings"]}
    assert len(targets) == 45
    assert not targets & {"0/1/0", "0/1/1", "0/1/12"}

    page = client.get("/api/v1/onus", params={"run_state": "online", "limit": 1}).json()
    assert page["total"] == 9
    assert client.get(f"/api/v1/olts/{olt['id']}/unconfigured-onus").json()["total"] == 2

    onu_url = f"/api/v1/onus/{page['items'][0]['id']}"
    reading = client.post(f"{onu_url}/signal-readings")
    asyncio.run(run_worker(lab, wait=False))
    assert client.get(reading.headers["location"]).json()["status"] == "succeeded"
    assert client.get(onu_url).json()["signal"]["olt_rx_dbm"] == -30.0

    page = client.get("/api/v1/audit-events", params={"action": "signal_reading"}).json()
    assert [event["commands"] for event in page["items"]] == [
        [
            "display ont info summary 0/1/0",
            "interface gpon 0/1",
            "display ont optical-info 0 all",
        ]
    ]
