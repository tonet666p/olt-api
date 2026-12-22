"""Sincronización y medición: de la petición al resultado, pasando por la cola y el worker."""

import asyncio
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fake_olt import OTHER_PORT, PORT, FakeOlt, make_onu, make_signal
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from olt_api.core.config import Settings
from olt_api.db.engine import create_engine
from olt_api.drivers.base import (
    Board,
    CommandError,
    OltAuthenticationError,
    OltUnreachableError,
    ParseError,
)
from olt_api.jobs import queue
from olt_api.jobs.tasks import fail_lost_jobs
from olt_api.services.execution import WorkerContext

pytestmark = pytest.mark.db

Work = Callable[[], None]
A, B, C = "4857544300000001", "4857544300000002", "4857544300000003"


@pytest.fixture
def run(client: TestClient, work: Work) -> Callable[[str], dict[str, Any]]:
    """Pide un trabajo, deja que el worker lo atienda y devuelve cómo terminó."""

    def run(path: str) -> dict[str, Any]:
        response = client.post(f"/api/v1{path}")
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "queued"
        work()
        job: dict[str, Any] = client.get(response.headers["location"]).json()
        return job

    return run


Run = Callable[[str], dict[str, Any]]


def onus(client: TestClient, **params: str | int) -> dict[str, dict[str, Any]]:
    page = client.get("/api/v1/onus", params=params).json()
    assert page["total"] == len(page["items"])
    return {onu["serial_number"]: onu for onu in page["items"]}


def test_sync_stores_what_the_olt_reports(
    client: TestClient, olt: FakeOlt, olt_id: int, run: Run
) -> None:
    olt.onus[PORT] = [make_onu(A, 1), make_onu(B, 2, online=False)]
    olt.detect(C)
    job = run(f"/olts/{olt_id}/sync")
    assert (job["status"], job["warnings"], job["error_code"]) == ("succeeded", [], None)
    assert job["started_at"] and job["finished_at"]

    stored = client.get(f"/api/v1/olts/{olt_id}").json()
    assert (stored["product"], stored["patch"]) == ("MA5800-X7", "SPH613")
    assert stored["last_synced_at"]

    found = onus(client, olt_id=olt_id)
    assert set(found) == {A, B}
    detail = client.get(f"/api/v1/onus/{found[A]['id']}").json()
    assert detail == found[A]
    assert (detail["slot"], detail["port"], detail["onu_id"]) == (1, 0, 1)
    assert detail["last_up_at"] == "2026-12-21T18:55:42"
    assert detail["signal"] is None

    pending = client.get(f"/api/v1/olts/{olt_id}/unconfigured-onus").json()
    assert [onu["serial_number"] for onu in pending["items"]] == [C]
    assert olt.sessions == 1


def test_onu_filters(client: TestClient, olt: FakeOlt, olt_id: int, run: Run) -> None:
    olt.onus[PORT] = [make_onu(A, 1), make_onu(B, 2, online=False)]
    olt.onus[OTHER_PORT] = [make_onu(C, 3, port=OTHER_PORT)]
    run(f"/olts/{olt_id}/sync")
    assert set(onus(client, run_state="offline")) == {B}
    assert set(onus(client, slot=1, port=1)) == {C}
    assert set(onus(client, search=A[-6:].lower())) == {A}
    assert set(onus(client, search="CLIENTE_3")) == {C}
    # "%" se busca como texto, no como comodín.
    assert onus(client, search="%") == {}
    assert onus(client, olt_id=olt_id + 1) == {}


def test_an_onu_keeps_its_id_when_it_moves_and_disappears_when_removed(
    client: TestClient, olt: FakeOlt, olt_id: int, run: Run
) -> None:
    olt.onus[PORT] = [make_onu(A, 1), make_onu(B, 2)]
    olt.detect(C)
    run(f"/olts/{olt_id}/sync")
    before = onus(client)[A]["id"]
    olt.onus = {PORT: [], OTHER_PORT: [make_onu(A, 7, port=OTHER_PORT)]}
    olt.unconfigured = []
    run(f"/olts/{olt_id}/sync")
    after = onus(client)
    assert set(after) == {A}
    assert (after[A]["id"], after[A]["port"], after[A]["onu_id"]) == (before, 1, 7)
    assert client.get(f"/api/v1/olts/{olt_id}/unconfigured-onus").json()["total"] == 0


def test_what_cannot_be_read_is_a_warning_and_keeps_its_data(
    client: TestClient, olt: FakeOlt, olt_id: int, run: Run
) -> None:
    olt.onus = {PORT: [make_onu(A)], OTHER_PORT: [make_onu(B, port=OTHER_PORT)]}
    olt.detect(C)
    run(f"/olts/{olt_id}/sync")
    before = onus(client)

    olt.boards.append(Board(slot=5, name="H999XXXX", status="Normal", online=None))
    olt.onus[OTHER_PORT] = CommandError("display", "Failure: motivo")
    olt.unconfigured = ParseError("Formato inesperado.", "cliente privado")
    job = run(f"/olts/{olt_id}/sync")
    assert job["status"] == "succeeded"
    assert {(w["target"], w["code"]) for w in job["warnings"]} == {
        ("slot 5", "board_unknown"),
        ("0/1/1", "olt_command_rejected"),
        ("unconfigured_onus", "olt_output_unexpected"),
    }
    assert "cliente privado" not in str(job)
    after = onus(client)
    assert after[B] == before[B]
    assert after[A]["last_synced_at"] > before[A]["last_synced_at"]
    assert client.get(f"/api/v1/olts/{olt_id}/unconfigured-onus").json()["total"] == 1


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (OltUnreachableError("No hay respuesta de la OLT."), "olt_unreachable"),
        (OltAuthenticationError("La OLT rechazó las credenciales."), "olt_authentication_failed"),
        (RuntimeError("detalle interno"), "internal_error"),
    ],
)
def test_a_failed_job_says_why(
    client: TestClient, olt: FakeOlt, olt_id: int, run: Run, error: Exception, code: str
) -> None:
    olt.connection_error = error
    job = run(f"/olts/{olt_id}/sync")
    assert (job["status"], job["error_code"]) == ("failed", code)
    assert "detalle interno" not in str(job)
    assert client.get(f"/api/v1/olts/{olt_id}").json()["last_synced_at"] is None


def test_sync_fails_if_no_port_can_be_read(olt: FakeOlt, olt_id: int, run: Run) -> None:
    olt.onus = {PORT: ParseError("Formato inesperado.", "")}
    assert run(f"/olts/{olt_id}/sync")["error_code"] == "olt_output_unexpected"


def test_a_second_click_reuses_the_waiting_job(
    client: TestClient, olt: FakeOlt, olt_id: int, work: Work, database: psycopg.Connection
) -> None:
    first, second = (client.post(f"/api/v1/olts/{olt_id}/sync") for _ in range(2))
    # El bloqueo de la cola es lo que impide dos sesiones a la vez en la misma OLT.
    locks = database.execute("SELECT lock FROM procrastinate_jobs").fetchall()
    assert locks == [(f"olt:{olt_id}",)]
    assert first.headers["location"] == second.headers["location"]
    work()
    assert olt.sessions == 1
    third = client.post(f"/api/v1/olts/{olt_id}/sync")
    assert third.headers["location"] != first.headers["location"]


def test_signal_reading(client: TestClient, olt: FakeOlt, olt_id: int, run: Run) -> None:
    olt.onus[PORT] = [make_onu(A, 1), make_onu(B, 2)]
    run(f"/olts/{olt_id}/sync")
    onu_pk = onus(client)[A]["id"]
    # Desde la sincronización, las dos ONUs intercambiaron su posición.
    olt.onus[PORT] = [make_onu(B, 1), make_onu(A, 2)]
    olt.signals = [make_signal(1, -30.0), make_signal(2, -24.95)]
    job = run(f"/onus/{onu_pk}/signal-readings")
    assert (job["status"], job["onu_id"]) == ("succeeded", onu_pk)
    assert client.get(f"/api/v1/onus/{onu_pk}").json()["signal"]["olt_rx_dbm"] == -24.95
    # La OLT mide todo el puerto, así que se guarda también la otra.
    assert onus(client)[B]["signal"]["olt_rx_dbm"] == -30.0
    # Una segunda medición reemplaza la anterior y una sincronización no la borra.
    olt.signals = [make_signal(2, -26.0)]
    run(f"/onus/{onu_pk}/signal-readings")
    run(f"/olts/{olt_id}/sync")
    assert onus(client)[A]["signal"]["olt_rx_dbm"] == -26.0


@pytest.mark.parametrize(
    ("now_in_port", "code"),
    [
        ([], "onu_moved"),
        ([make_onu(A, online=False)], "onu_offline"),
        ([make_onu(A)], "signal_not_reported"),
    ],
)
def test_signal_reading_that_cannot_be_taken(
    client: TestClient, olt: FakeOlt, olt_id: int, run: Run, now_in_port: list[Any], code: str
) -> None:
    olt.onus[PORT] = [make_onu(A)]
    run(f"/olts/{olt_id}/sync")
    olt.onus[PORT] = now_in_port
    job = run(f"/onus/{onus(client)[A]['id']}/signal-readings")
    assert (job["status"], job["error_code"]) == ("failed", code)


def test_queue_failure_is_reported_and_does_not_block_the_next_try(
    client: TestClient, olt_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*_: object) -> int:
        raise ConnectionError

    with monkeypatch.context() as patch:
        patch.setattr(queue.ProcrastinateQueue, "enqueue", fail)
        response = client.post(f"/api/v1/olts/{olt_id}/sync")
    assert (response.status_code, response.json()["code"]) == (503, "queue_unavailable")
    assert client.get("/api/v1/jobs/1").json()["status"] == "failed"
    assert client.post(f"/api/v1/olts/{olt_id}/sync").status_code == 202


def test_lost_jobs_are_closed_and_free_the_olt(
    client: TestClient,
    olt: FakeOlt,
    olt_id: int,
    run: Run,
    settings: Settings,
    database: psycopg.Connection,
) -> None:
    client.post(f"/api/v1/olts/{olt_id}/sync")
    # Un worker tomó el trabajo y murió: dejó de dar señales de vida.
    database.execute(
        "WITH dead AS (INSERT INTO procrastinate_workers (last_heartbeat)"
        " VALUES (now() - interval '1 hour') RETURNING id)"
        " UPDATE procrastinate_jobs SET status = 'doing', worker_id = (SELECT id FROM dead)"
    )
    database.execute("UPDATE jobs SET status = 'running', started_at = now()")
    # Y la API se cortó antes de encolar otro.
    database.execute(
        "INSERT INTO jobs (olt_id, kind, created_at)"
        " VALUES (%s, 'sync_olt', now() - interval '1 hour')",
        (olt_id,),
    )

    async def clean() -> None:
        engine = create_engine(settings.database_url)
        app = queue.create_queue_app(settings.database_url)
        async with app.open_async():
            await fail_lost_jobs(app, WorkerContext(async_sessionmaker(engine), olt))
        await engine.dispose()

    asyncio.run(clean())
    assert client.get("/api/v1/jobs/1").json()["error_code"] == "worker_lost"
    assert client.get("/api/v1/jobs/2").json()["error_code"] == "queue_unavailable"
    assert run(f"/olts/{olt_id}/sync")["status"] == "succeeded"
