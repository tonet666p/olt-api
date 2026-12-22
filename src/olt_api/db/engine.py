"""Conexión asíncrona a PostgreSQL."""

from pydantic import SecretStr
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def create_engine(database_url: SecretStr) -> AsyncEngine:
    url = make_url(database_url.get_secret_value()).set(drivername="postgresql+asyncpg")
    # hide_parameters: los errores de SQLAlchemy incluirían los datos de la consulta en el log.
    return create_async_engine(url, pool_pre_ping=True, hide_parameters=True)
