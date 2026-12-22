"""Base de datos de pruebas y configuración ficticia."""

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from pydantic import SecretStr

# Importar la aplicación exige que las variables existan.
os.environ.setdefault("OLT_API_DATABASE_URL", "postgresql://nadie@127.0.0.1:1/no_existe")
os.environ.setdefault("OLT_API_CREDENTIALS_KEY", "A" * 43 + "=")

from olt_api.core.config import Settings, get_settings

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="session")
def settings() -> Iterator[Settings]:
    url = os.environ.get(
        "OLT_API_TEST_DATABASE_URL",
        "postgresql://postgres:postgres@127.0.0.1:5432/olt_api_test",
    )
    # La base se vacía por completo: el nombre evita borrar otra por error.
    assert url.endswith("_test"), "la base de pruebas debe terminar en _test"
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(url),
        credentials_key=SecretStr(Fernet.generate_key().decode()),
    )
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("DROP SCHEMA public CASCADE")
        connection.execute("CREATE SCHEMA public")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("OLT_API_DATABASE_URL", url)
        get_settings.cache_clear()
        command.upgrade(Config(ROOT / "alembic.ini"), "heads")
    get_settings.cache_clear()
    yield settings


@pytest.fixture
def database(settings: Settings) -> Iterator[psycopg.Connection]:
    with psycopg.connect(settings.database_url.get_secret_value(), autocommit=True) as connection:
        connection.execute(
            "TRUNCATE olts, procrastinate_jobs, procrastinate_workers RESTART IDENTITY CASCADE"
        )
        yield connection
