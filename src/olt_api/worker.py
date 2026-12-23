"""Worker: el único proceso que abre sesiones con las OLTs."""

import asyncio
from collections.abc import Callable

from sqlalchemy.ext.asyncio import async_sessionmaker

from olt_api.core.config import Settings, get_settings
from olt_api.core.logging import configure_logging
from olt_api.core.security import CredentialCipher
from olt_api.db.engine import create_engine
from olt_api.db.models import Olt
from olt_api.drivers.base import OltDriver
from olt_api.drivers.registry import read_olt, write_olt
from olt_api.drivers.session import ConnectionParams
from olt_api.jobs.queue import create_queue_app
from olt_api.jobs.tasks import CONTEXT_KEY, register_tasks
from olt_api.services.execution import OltAccess, WorkerContext


def create_access(settings: Settings) -> tuple[OltAccess, OltAccess]:
    """Devuelve cómo leer y cómo escribir en una OLT."""
    cipher = CredentialCipher(settings.credentials_key)

    def connection(olt: Olt) -> ConnectionParams:
        return ConnectionParams(
            device_type=olt.platform,
            host=olt.host,
            port=olt.port,
            username=olt.username,
            password=cipher.decrypt(olt.password_encrypted),
            ssh_strict=settings.ssh_strict,
        )

    def read[T](
        olt: Olt, operation: Callable[[OltDriver], T], on_command: Callable[[str], None], /
    ) -> T:
        return read_olt(connection(olt), operation, on_command)

    def write[T](
        olt: Olt, operation: Callable[[OltDriver], T], on_command: Callable[[str], None], /
    ) -> T:
        return write_olt(connection(olt), operation, on_command)

    return read, write


async def run_worker(settings: Settings, *, wait: bool = True) -> None:
    """Atiende la cola. Con ``wait=False`` termina al vaciarla."""
    configure_logging(settings.log_level)
    engine = create_engine(settings.database_url)
    read, write = create_access(settings)
    context = WorkerContext(
        sessions=async_sessionmaker(engine, expire_on_commit=False),
        read_olt=read,
        write_olt=write,
        cipher=CredentialCipher(settings.credentials_key),
    )
    app = create_queue_app(settings.database_url)
    register_tasks(app)
    try:
        async with app.open_async():
            await app.run_worker_async(
                concurrency=settings.worker_concurrency,
                wait=wait,
                # El historial está en la tabla jobs; la cola no necesita guardarlo.
                delete_jobs="always",
                additional_context={CONTEXT_KEY: context},
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_worker(get_settings()))
