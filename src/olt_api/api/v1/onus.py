"""Rutas de ONUs autorizadas."""

from http import HTTPStatus
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Response

from olt_api.api.dependencies import (
    JOB_LOCATION,
    CipherDep,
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
from olt_api.schemas.onus import OnuCreate, OnuRead, WritePlanRead
from olt_api.schemas.page import Page
from olt_api.services import jobs, onus, provisioning

router = APIRouter(prefix="/onus", tags=["onus"])

DryRun = Annotated[
    bool, Query(description="Con `true`, devuelve los comandos y no cambia ni encola nada.")
]
_PLAN: dict[int | str, dict[str, Any]] = {
    200: {"model": WritePlanRead, "description": "Vista previa, con `dry_run=true`"},
    202: {"model": JobRead, "description": "Trabajo encolado", **JOB_LOCATION},
}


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


@router.post(
    "",
    operation_id="create_onu",
    summary="Dar de alta una ONU",
    status_code=HTTPStatus.ACCEPTED,
    response_model=JobRead | WritePlanRead,
    responses={
        **_PLAN,
        **problems(
            {
                404: "olt_not_found",
                409: "write_disabled`, `onu_already_exists`, `onu_not_detected`, "
                "`onu_write_in_progress`, `pon_port_full` o `idempotency_key_reused",
                422: "validation_error` o `idempotency_key_required",
                503: "queue_unavailable",
            }
        ),
    },
)
async def create_onu(
    data: OnuCreate,
    current: OperatorDep,
    session: SessionDep,
    queue: QueueDep,
    cipher: CipherDep,
    response: Response,
    dry_run: DryRun = False,
    idempotency_key: Annotated[
        str | None,
        Header(
            min_length=1,
            max_length=200,
            description="Valor único por alta, por ejemplo un UUID. Obligatorio sin `dry_run`: "
            "repetirlo devuelve el mismo trabajo en vez de crear otra ONU.",
        ),
    ] = None,
) -> JobRead | WritePlanRead:
    """La ONU debe estar entre las detectadas sin autorizar, y la OLT admitir escrituras."""
    if dry_run:
        response.status_code = HTTPStatus.OK
        return WritePlanRead.from_plan(await provisioning.preview_creation(session, data))
    job = await provisioning.request_creation(
        session, queue, cipher, current.actor, data, idempotency_key
    )
    set_job_location(response, job)
    return JobRead.model_validate(job)


@router.delete(
    "/{onu_id}",
    operation_id="delete_onu",
    summary="Dar de baja una ONU",
    status_code=HTTPStatus.ACCEPTED,
    response_model=JobRead | WritePlanRead,
    responses={
        **_PLAN,
        **problems({404: "onu_not_found", 409: "write_disabled", 503: "queue_unavailable"}),
    },
)
async def delete_onu(
    onu_id: int,
    current: OperatorDep,
    session: SessionDep,
    queue: QueueDep,
    response: Response,
    dry_run: DryRun = False,
) -> JobRead | WritePlanRead:
    """Deja al cliente sin servicio. Si ya hay una baja en curso para esa ONU, devuelve esa."""
    if dry_run:
        response.status_code = HTTPStatus.OK
        return WritePlanRead.from_plan(await provisioning.preview_removal(session, onu_id))
    job = await provisioning.request_removal(session, queue, current.actor, onu_id)
    set_job_location(response, job)
    return JobRead.model_validate(job)
