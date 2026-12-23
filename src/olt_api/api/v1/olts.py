"""Rutas del inventario de OLTs."""

from http import HTTPStatus

from fastapi import APIRouter, Response

from olt_api.api.dependencies import (
    JOB_LOCATION,
    AdminDep,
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
from olt_api.schemas.olts import OltCreate, OltRead, OltUpdate
from olt_api.schemas.onus import UnconfiguredOnuRead
from olt_api.schemas.page import Page
from olt_api.services import jobs, olts

router = APIRouter(prefix="/olts", tags=["olts"])


@router.get("", operation_id="list_olts", summary="Listar OLTs")
async def list_olts(
    _: ViewerDep, session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[OltRead]:
    items, total = await repositories.list_olts(session, limit, offset)
    return Page(
        items=[OltRead.model_validate(olt) for olt in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    operation_id="create_olt",
    summary="Registrar una OLT",
    status_code=HTTPStatus.CREATED,
    responses=problems({409: "olt_name_taken` u `olt_address_taken"}),
)
async def create_olt(
    data: OltCreate,
    current: AdminDep,
    session: SessionDep,
    cipher: CipherDep,
    response: Response,
) -> OltRead:
    """Solo la guarda: no se conecta al equipo hasta que se pida una sincronización."""
    olt = await olts.create_olt(session, cipher, current.actor, data)
    response.headers["Location"] = f"/api/v1/olts/{olt.id}"
    return OltRead.model_validate(olt)


@router.get(
    "/{olt_id}",
    operation_id="get_olt",
    summary="Ver una OLT",
    responses=problems({404: "olt_not_found"}),
)
async def get_olt(olt_id: int, _: ViewerDep, session: SessionDep) -> OltRead:
    return OltRead.model_validate(await olts.get_olt(session, olt_id))


@router.patch(
    "/{olt_id}",
    operation_id="update_olt",
    summary="Editar una OLT",
    responses=problems({404: "olt_not_found", 409: "olt_name_taken` u `olt_address_taken"}),
)
async def update_olt(
    olt_id: int, data: OltUpdate, current: AdminDep, session: SessionDep, cipher: CipherDep
) -> OltRead:
    olt = await olts.update_olt(session, cipher, current.actor, olt_id, data)
    return OltRead.model_validate(olt)


@router.delete(
    "/{olt_id}",
    operation_id="delete_olt",
    summary="Quitar una OLT del inventario",
    status_code=HTTPStatus.NO_CONTENT,
    responses=problems({404: "olt_not_found", 409: "olt_has_active_jobs"}),
)
async def delete_olt(olt_id: int, current: AdminDep, session: SessionDep) -> None:
    """Borra también sus ONUs y trabajos guardados. No cambia nada en el equipo."""
    await olts.delete_olt(session, current.actor, olt_id)


@router.post(
    "/{olt_id}/sync",
    operation_id="sync_olt",
    summary="Releer la OLT",
    status_code=HTTPStatus.ACCEPTED,
    responses={202: JOB_LOCATION, **problems({404: "olt_not_found", 503: "queue_unavailable"})},
)
async def sync_olt(
    olt_id: int, current: OperatorDep, session: SessionDep, queue: QueueDep, response: Response
) -> JobRead:
    """Si ya hay una sincronización en espera, devuelve esa."""
    job = await jobs.request_job(session, queue, current.actor, olt_id=olt_id, kind="sync_olt")
    set_job_location(response, job)
    return JobRead.model_validate(job)


@router.get(
    "/{olt_id}/unconfigured-onus",
    operation_id="list_unconfigured_onus",
    summary="Listar ONUs detectadas sin autorizar",
    responses=problems({404: "olt_not_found"}),
)
async def list_unconfigured_onus(
    olt_id: int, _: ViewerDep, session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[UnconfiguredOnuRead]:
    """Las que había en la última sincronización."""
    await olts.get_olt(session, olt_id)
    items, total = await repositories.list_unconfigured_onus(session, olt_id, limit, offset)
    return Page(
        items=[UnconfiguredOnuRead.model_validate(onu) for onu in items],
        total=total,
        limit=limit,
        offset=offset,
    )
