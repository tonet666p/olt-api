"""Inventario de OLTs."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import CredentialCipher
from olt_api.db import repositories
from olt_api.db.models import Olt
from olt_api.schemas.olts import OltCreate, OltUpdate
from olt_api.services.errors import ConflictError, NotFoundError


async def get_olt(session: AsyncSession, olt_id: int) -> Olt:
    olt = await session.get(Olt, olt_id)
    if olt is None:
        raise NotFoundError("olt_not_found", "La OLT no existe.")
    return olt


async def create_olt(session: AsyncSession, cipher: CredentialCipher, data: OltCreate) -> Olt:
    olt = Olt(
        **data.model_dump(exclude={"password"}), password_encrypted=cipher.encrypt(data.password)
    )
    session.add(olt)
    await _commit(session)
    await session.refresh(olt)
    return olt


async def update_olt(
    session: AsyncSession, cipher: CredentialCipher, olt_id: int, data: OltUpdate
) -> Olt:
    olt = await get_olt(session, olt_id)
    for field, value in data.model_dump(exclude={"password"}, exclude_unset=True).items():
        setattr(olt, field, value)
    if data.password is not None:
        olt.password_encrypted = cipher.encrypt(data.password)
    await _commit(session)
    await session.refresh(olt)
    return olt


async def delete_olt(session: AsyncSession, olt_id: int) -> None:
    """Quita la OLT del inventario con sus ONUs y trabajos. No toca el equipo."""
    olt = await repositories.lock_olt(session, olt_id)
    if olt is None:
        raise NotFoundError("olt_not_found", "La OLT no existe.")
    if await repositories.has_active_jobs(session, olt_id):
        raise ConflictError("olt_has_active_jobs", "La OLT tiene trabajos sin terminar.")
    await session.delete(olt)
    await session.commit()


async def _commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        if "uq_olts_host_port" in str(exc.orig):
            raise ConflictError(
                "olt_address_taken", "Ya hay una OLT con esa dirección y puerto."
            ) from exc
        raise ConflictError("olt_name_taken", "Ya hay una OLT con ese nombre.") from exc
