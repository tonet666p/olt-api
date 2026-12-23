"""Router de la versión 1. Cada recurso se incluye aquí."""

from fastapi import APIRouter

from olt_api.api.dependencies import problems
from olt_api.api.v1 import audit_events, auth, jobs, olts, onus, users
from olt_api.schemas.problem import Problem

router = APIRouter(
    prefix="/api/v1",
    responses={422: {"model": Problem, "description": "La petición no es válida"}},
)
router.include_router(auth.router)
for resource in (olts, onus, jobs, users, audit_events):
    router.include_router(
        resource.router,
        responses=problems({401: "not_authenticated", 403: "insufficient_role"}),
    )
