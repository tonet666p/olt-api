"""Configuración leída de variables de entorno ``OLT_API_*`` o de ``.env``."""

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OLT_API_", env_file=".env", extra="ignore")

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    cors_origins: list[str] = []
    # postgresql://usuario:clave@host:puerto/base
    database_url: SecretStr
    # Clave Fernet que cifra las contraseñas de las OLTs. Si se pierde, hay que volver a cargarlas.
    credentials_key: SecretStr
    # Firma los tokens de sesión. Al cambiarla, todos tienen que volver a iniciar sesión.
    jwt_key: SecretStr = Field(min_length=32)
    # Cuánto dura un inicio de sesión.
    access_token_minutes: int = Field(default=60, ge=1, le=24 * 60)
    # Exige que la clave SSH de cada OLT esté en known_hosts. Solo se desactiva en el laboratorio.
    ssh_strict: bool = True
    # OLTs distintas que el worker atiende a la vez; en cada una hay siempre una sola sesión.
    worker_concurrency: int = Field(default=5, ge=1)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql://"):
            raise ValueError("debe empezar con postgresql://")
        return value

    @field_validator("credentials_key")
    @classmethod
    def _check_credentials_key(cls, value: SecretStr) -> SecretStr:
        try:
            Fernet(value.get_secret_value())
        except ValueError:
            # Sin encadenar: el error original podría describir la clave.
            raise ValueError("no es una clave Fernet válida") from None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
