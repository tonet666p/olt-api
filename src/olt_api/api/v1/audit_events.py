"""Consulta de la auditoría."""

from fastapi import APIRouter
from pydantic import AwareDatetime

from olt_api.api.dependencies import AdminDep, Limit, Offset, SessionDep
from olt_api.db import repositories
from olt_api.schemas.audit import AuditAction, AuditEventRead
from olt_api.schemas.page import Page

router = APIRouter(prefix="/audit-events", tags=["audit"])


@router.get("", operation_id="list_audit_events", summary="Ver quién hizo qué")
async def list_audit_events(
    _: AdminDep,
    session: SessionDep,
    user_id: int | None = None,
    olt_id: int | None = None,
    action: AuditAction | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AuditEventRead]:
    """Del más reciente al más antiguo. Incluye `since` y excluye `until`."""
    items, total = await repositories.list_audit_events(
        session,
        user_id=user_id,
        olt_id=olt_id,
        action=action,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return Page(
        items=[AuditEventRead.model_validate(event) for event in items],
        total=total,
        limit=limit,
        offset=offset,
    )
