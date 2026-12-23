"""Cuentas de la API."""

import asyncio

from pydantic import SecretStr
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import hash_password
from olt_api.db import repositories
from olt_api.db.models import User
from olt_api.schemas.users import UserCreate, UserUpdate
from olt_api.services import audit, auth
from olt_api.services.audit import Actor
from olt_api.services.errors import ConflictError, NotFoundError, PermissionDeniedError


async def get_user(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise _not_found()
    return user


async def create_user(session: AsyncSession, actor: Actor, data: UserCreate) -> User:
    password_hash = await asyncio.to_thread(hash_password, data.password)
    user = User(username=data.username, role=data.role, password_hash=password_hash)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("username_taken", "Ya hay un usuario con ese nombre.") from exc
    audit.record(
        session,
        actor,
        "user_create",
        details={"user_id": user.id, "username": user.username, "role": user.role},
    )
    await session.commit()
    await session.refresh(user)
    return user


async def update_user(session: AsyncSession, actor: Actor, user_id: int, data: UserUpdate) -> User:
    password_hash = await asyncio.to_thread(hash_password, data.password) if data.password else None
    admins = await repositories.lock_active_admins(session)
    user = await repositories.lock_user(session, user_id)
    if user is None:
        raise _not_found()
    changes = data.model_dump(exclude={"password"}, exclude_unset=True)
    for field, value in changes.items():
        setattr(user, field, value)
    if admins == {user.id} and (user.role != "admin" or not user.is_active):
        raise ConflictError("last_admin", "Tiene que quedar al menos un administrador activo.")
    if password_hash is not None:
        user.password_hash = password_hash
    if password_hash is not None or not user.is_active:
        user.token_version += 1
    audit.record(
        session,
        actor,
        "user_update",
        details={
            "user_id": user.id,
            "username": user.username,
            **changes,
            "password_changed": password_hash is not None,
        },
    )
    await session.commit()
    return user


async def change_own_password(
    session: AsyncSession, actor: Actor, user: User, current: SecretStr, new: SecretStr
) -> User:
    """Cierra las demás sesiones del usuario. Quien llama debe entregarle un token nuevo."""
    if not await auth.password_matches(session, actor, "password_change", user, current):
        raise PermissionDeniedError("current_password_invalid", "La contraseña actual no es esa.")
    user.password_hash = await asyncio.to_thread(hash_password, new)
    user.token_version = User.token_version + 1
    audit.record(session, actor, "password_change")
    await session.commit()
    await session.refresh(user)
    return user


async def ensure_admin(session: AsyncSession, data: UserCreate) -> bool:
    """Crea el administrador o, si la cuenta existe, le devuelve el acceso.

    Es para la consola del servidor. Devuelve si la cuenta es nueva.
    """
    user = await repositories.find_user(session, data.username)
    if user is None:
        await create_user(session, audit.CONSOLE, data)
        return True
    update = UserUpdate(role=data.role, is_active=True, password=data.password)
    await update_user(session, audit.CONSOLE, user.id, update)
    return False


def _not_found() -> NotFoundError:
    return NotFoundError("user_not_found", "El usuario no existe.")
