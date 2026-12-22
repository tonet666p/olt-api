"""Seguimiento de trabajos."""

from fastapi import APIRouter

from olt_api.api.dependencies import SessionDep, problems
from olt_api.schemas.jobs import JobRead
from olt_api.services import jobs

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get(
    "/{job_id}",
    operation_id="get_job",
    summary="Ver un trabajo",
    responses=problems({404: "job_not_found"}),
)
async def get_job(job_id: int, session: SessionDep) -> JobRead:
    return JobRead.model_validate(await jobs.get_job(session, job_id))
