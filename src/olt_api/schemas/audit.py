"""Salida de la auditoría."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AuditAction = Literal[
    "login",
    "password_change",
    "user_create",
    "user_update",
    "olt_create",
    "olt_update",
    "olt_delete",
    "olt_sync",
    "signal_reading",
    "onu_create",
    "onu_delete",
]


class TranscriptEntry(BaseModel):
    command: str
    output: str | None = Field(description="Nula si la OLT no llegó a responder.")


class AuditEventRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 311,
                "created_at": "2026-12-22T21:29:50Z",
                "user_id": 2,
                "username": "ana",
                "source_ip": "192.0.2.50",
                "action": "signal_reading",
                "result": "succeeded",
                "error_code": None,
                "olt_id": 1,
                "onu_id": 85,
                "job_id": 40,
                "details": {},
                "commands": [
                    "display ont info summary 0/1/0",
                    "interface gpon 0/1",
                    "display ont optical-info 0 all",
                ],
                "transcript": None,
            }
        },
    )

    id: int
    created_at: datetime
    user_id: int | None = Field(
        description="Nulo si el usuario no existe o si se actuó desde la consola del servidor."
    )
    username: str | None = Field(
        description="Nombre que se escribió, exista o no. Nulo desde la consola del servidor."
    )
    source_ip: str | None
    action: AuditAction
    result: Literal["pending", "succeeded", "failed", "unknown"] = Field(
        description="`pending` mientras el trabajo no termina; `unknown` si no se sabe si la OLT "
        "aplicó el cambio."
    )
    error_code: str | None
    olt_id: int | None = Field(description="La OLT puede ya no existir.")
    onu_id: int | None
    job_id: int | None
    details: dict[str, Any] = Field(description="Datos de la acción. Nunca incluye contraseñas.")
    commands: list[str] | None = Field(
        description="Comandos enviados a la OLT, incluidos los reintentos. Nulo si la acción no "
        "habla con la OLT, si el trabajo no terminó o si se perdió el worker."
    )
    transcript: list[TranscriptEntry] | None = Field(
        description="Respuesta de la OLT a cada comando de escritura. Nulo si no hubo ninguno."
    )
