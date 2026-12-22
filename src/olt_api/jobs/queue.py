"""Lado de la API: encola sin importar las tareas ni Netmiko."""

from procrastinate import App, PsycopgConnector
from pydantic import SecretStr

RUN_JOB = "olt_api:run_job"


def create_queue_app(database_url: SecretStr) -> App:
    return App(connector=PsycopgConnector(conninfo=database_url.get_secret_value()))


class ProcrastinateQueue:
    def __init__(self, app: App) -> None:
        self._app = app

    async def enqueue(self, job_id: int, olt_id: int) -> int:
        # El bloqueo garantiza una sola sesión a la vez por OLT.
        deferrer = self._app.configure_task(RUN_JOB, lock=f"olt:{olt_id}")
        return await deferrer.defer_async(job_id=job_id)
