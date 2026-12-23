"""Registro de quién hizo qué."""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.db.models import AuditAction, AuditEvent, AuditResult


@dataclass(frozen=True)
class Actor:
    """Quien pide la acción. Sin nombre ni ``id`` cuando es la consola del servidor."""

    user_id: int | None = None
    username: str | None = None
    source_ip: str | None = None


CONSOLE = Actor()


def record(
    session: AsyncSession,
    actor: Actor,
    action: AuditAction,
    *,
    result: AuditResult = "succeeded",
    error_code: str | None = None,
    olt_id: int | None = None,
    onu_id: int | None = None,
    job_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Agrega el evento a la transacción en curso: se guarda junto con el cambio o ninguno.

    ``details`` se muestra a los administradores: nunca lleva contraseñas.
    """
    session.add(
        AuditEvent(
            user_id=actor.user_id,
            username=actor.username,
            source_ip=actor.source_ip,
            action=action,
            result=result,
            error_code=error_code,
            olt_id=olt_id,
            onu_id=onu_id,
            job_id=job_id,
            details=details or {},
        )
    )
