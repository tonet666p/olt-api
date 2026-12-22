"""Entorno de Alembic: usa la misma configuración y el mismo driver que la API."""

import asyncio

from alembic import context
from sqlalchemy import Connection

from olt_api.core.config import get_settings
from olt_api.db.engine import create_engine
from olt_api.db.models import Base


def include_name(name: str | None, type_: str, _: object) -> bool:
    """Deja fuera las tablas de Procrastinate, que tienen sus propias revisiones."""
    return not (type_ == "table" and name and name.startswith("procrastinate_"))


def run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        include_name=include_name,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = create_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


asyncio.run(main())
