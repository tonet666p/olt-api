"""Router de la versión 1. Cada recurso se incluye aquí."""

from fastapi import APIRouter

from olt_api.schemas.problem import Problem

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": Problem, "description": "La petición no es válida"}},
)
