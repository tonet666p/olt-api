"""Rutas de ONUs autorizadas."""

from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from olt_api.api.dependencies import (
    JOB_LOCATION,
    Limit,
    Offset,
    OperatorDep,
    QueueDep,
    SessionDep,
    ViewerDep,
    problems,
    set_job_location,
)
from olt_api.db import repositories
from olt_api.schemas.jobs import JobRead
from olt_api.schemas.onus import OnuRead
from olt_api.schemas.page import Page
from olt_api.services import jobs, onus

router = APIRouter(prefix="/onus", tags=["onus"])


@router.get("", operation_id="list_onus", summary="Buscar ONUs")
async def list_onus(
    _: ViewerDep,
    session: SessionDep,
    olt_id: int | None = None,
    slot: int | None = None,
    port: int | None = None,
    run_state: Literal["online", "offline"] | None = None,
    search: Annotated[
        str | None, Query(max_length=100, description="Parte del serial o de la descripción.")
    ] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[OnuRead]:
    items, total = await repositories.list_onus(
        session,
        olt_id=olt_id,
        slot=slot,
        port=port,
        run_state=run_state,
        search=search,
        limit=limit,
        offset=offset,
    )
    return Page(
        items=[OnuRead.model_validate(onu) for onu in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{onu_id}",
    operation_id="get_onu",
    summary="Ver una ONU",
    responses=problems({404: "onu_not_found"}),
)
async def get_onu(onu_id: int, _: ViewerDep, session: SessionDep) -> OnuRead:
    return OnuRead.model_validate(await onus.get_onu(session, onu_id))


@router.post(
    "/{onu_id}/signal-readings",
    operation_id="create_signal_reading",
    summary="Medir la señal óptica",
    status_code=HTTPStatus.ACCEPTED,
    responses={202: JOB_LOCATION, **problems({404: "onu_not_found", 503: "queue_unavailable"})},
)
async def create_signal_reading(
    onu_id: int, current: OperatorDep, session: SessionDep, queue: QueueDep, response: Response
) -> JobRead:
    """Al terminar el trabajo, la medición queda en el campo `signal` de la ONU."""
    onu = await onus.get_onu(session, onu_id)
    job = await jobs.request_job(
        session, queue, current.actor, olt_id=onu.olt_id, kind="measure_signal", onu_id=onu.id
    )
    set_job_location(response, job)
    return JobRead.model_validate(job)
