"""Consulta de ONUs guardadas."""

from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.db.models import Onu
from olt_api.services.errors import NotFoundError


async def get_onu(session: AsyncSession, onu_id: int) -> Onu:
    onu = await session.get(Onu, onu_id)
    if onu is None:
        raise NotFoundError("onu_not_found", "La ONU no existe.")
    return onu
