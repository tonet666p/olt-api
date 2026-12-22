"""Comprobación de que el proceso de la API responde."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

router = APIRouter(tags=["health"])


class Health(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"status": "ok"}})

    status: Literal["ok"] = "ok"


@router.get("/health", operation_id="get_health", summary="Estado de la API")
async def get_health() -> Health:
    return Health()
