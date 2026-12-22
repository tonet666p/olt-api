"""Salida de los trabajos."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobWarning(BaseModel):
    target: str = Field(description="Parte que no se pudo leer: un puerto, una ranura o una lista.")
    code: str
    detail: str


class JobRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 40,
                "olt_id": 1,
                "onu_id": None,
                "kind": "sync_olt",
                "status": "succeeded",
                "error_code": None,
                "error_detail": None,
                "warnings": [
                    {
                        "target": "0/2/5",
                        "code": "olt_output_unexpected",
                        "detail": "Formato inesperado al leer el estado de las ONUs.",
                    }
                ],
                "created_at": "2026-12-22T21:29:50Z",
                "started_at": "2026-12-22T21:29:51Z",
                "finished_at": "2026-12-22T21:30:00Z",
            }
        },
    )

    id: int
    olt_id: int
    onu_id: int | None
    kind: Literal["sync_olt", "measure_signal"]
    status: Literal["queued", "running", "succeeded", "failed", "unknown"]
    error_code: str | None = Field(description="Código estable de la causa si falló.")
    error_detail: str | None
    warnings: list[JobWarning] = Field(
        description="Lo que no se pudo leer. Esos datos conservan su fecha anterior."
    )
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
