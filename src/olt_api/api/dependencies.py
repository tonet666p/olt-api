"""Dependencias comunes de las rutas."""

from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import CredentialCipher
from olt_api.db.models import Job
from olt_api.schemas.problem import Problem
from olt_api.services.jobs import JobQueue


async def _get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as session:
        yield session


def _get_cipher(request: Request) -> CredentialCipher:
    cipher: CredentialCipher = request.app.state.cipher
    return cipher


def _get_queue(request: Request) -> JobQueue:
    queue: JobQueue = request.app.state.queue
    return queue


SessionDep = Annotated[AsyncSession, Depends(_get_session)]
CipherDep = Annotated[CredentialCipher, Depends(_get_cipher)]
QueueDep = Annotated[JobQueue, Depends(_get_queue)]

Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


def problems(codes: dict[int, str]) -> dict[int | str, dict[str, Any]]:
    """Documenta los errores de una ruta a partir de su estado y su ``code``."""
    return {
        status: {"model": Problem, "description": f"`code`: {code}"}
        for status, code in codes.items()
    }


JOB_LOCATION: dict[str, Any] = {
    "headers": {
        "Location": {"description": "Ruta del trabajo creado.", "schema": {"type": "string"}}
    }
}


def set_job_location(response: Response, job: Job) -> None:
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
