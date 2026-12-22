"""Router de la versión 1. Cada recurso se incluye aquí."""

from fastapi import APIRouter

from olt_api.api.v1 import jobs, olts, onus
from olt_api.schemas.problem import Problem

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": Problem, "description": "La petición no es válida"}},
)
router.include_router(olts.router)
router.include_router(onus.router)
router.include_router(jobs.router)
