"""Inicio de sesión y comprobación de tokens."""

import asyncio
import re
from datetime import timedelta
from functools import cache

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import TokenClaims, hash_password, verify_password
from olt_api.db import repositories
from olt_api.db.models import AuditAction, User
from olt_api.schemas.users import USERNAME_PATTERN
from olt_api.services import audit
from olt_api.services.audit import Actor
from olt_api.services.errors import AuthenticationError, TooManyAttemptsError

# Contraseñas fallidas que se admiten por usuario y dirección IP.
MAX_FAILURES = 10
FAILURE_WINDOW = timedelta(minutes=15)


@cache
def _dummy_hash() -> str:
    return hash_password(SecretStr("nadie usa esta contraseña"))


async def log_in(
    session: AsyncSession, username: str, password: SecretStr, source_ip: str | None
) -> User:
    username = username.strip().lower()
    if not re.fullmatch(USERNAME_PATTERN, username):
        # No puede existir. No se audita: suele ser la contraseña escrita en el campo equivocado.
        raise _invalid_credentials()
    user = await repositories.find_user(session, username)
    actor = Actor(user.id if user else None, username, source_ip)
    if not await password_matches(session, actor, "login", user, password):
        raise _invalid_credentials()
    assert user is not None  # noqa: S101
    audit.record(session, actor, "login")
    await session.commit()
    return user


async def password_matches(
    session: AsyncSession,
    actor: Actor,
    action: AuditAction,
    user: User | None,
    password: SecretStr,
) -> bool:
    """Comprueba la contraseña de una cuenta activa. Registra y limita los intentos fallidos."""
    assert actor.username is not None  # noqa: S101
    failures, retry_after = await repositories.failed_passwords(
        session, actor.username, actor.source_ip, FAILURE_WINDOW
    )
    if failures >= MAX_FAILURES:
        raise TooManyAttemptsError(
            "too_many_attempts", "Demasiados intentos fallidos. Espera unos minutos.", retry_after
        )
    # Si el usuario no existe se verifica igual, para que la demora no lo delate.
    password_hash = user.password_hash if user else await asyncio.to_thread(_dummy_hash)
    matches = await asyncio.to_thread(verify_password, password, password_hash)
    if user and user.is_active and matches:
        return True
    audit.record(session, actor, action, result="failed", error_code="invalid_credentials")
    await session.commit()
    return False


async def get_authenticated_user(session: AsyncSession, claims: TokenClaims | None) -> User:
    """Relee la cuenta en cada petición: desactivarla o cambiar su rol vale de inmediato."""
    user = await session.get(User, claims.user_id) if claims else None
    if (
        user is None
        or claims is None
        or not user.is_active
        or user.token_version != claims.token_version
    ):
        raise AuthenticationError("not_authenticated", "Inicia sesión para continuar.")
    return user


def _invalid_credentials() -> AuthenticationError:
    return AuthenticationError("invalid_credentials", "Usuario o contraseña incorrectos.")
