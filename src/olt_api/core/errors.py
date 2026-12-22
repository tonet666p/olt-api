"""Errores de la API en ``application/problem+json`` con un ``code`` estable."""

import logging
from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from olt_api.schemas.problem import FieldError, Problem
from olt_api.services.errors import (
    ConflictError,
    NotFoundError,
    ServiceError,
    UnavailableError,
)

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Error de negocio que la interfaz distingue por ``code``."""

    def __init__(self, status: HTTPStatus, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def _problem(
    status: HTTPStatus,
    code: str,
    detail: str,
    errors: list[FieldError] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    problem = Problem(
        title=status.phrase, status=status.value, detail=detail, code=code, errors=errors
    )
    return JSONResponse(
        problem.model_dump(exclude_none=True),
        status_code=status.value,
        headers=headers,
        media_type="application/problem+json",
    )


async def _handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
    return _problem(exc.status, exc.code, exc.detail)


_SERVICE_ERROR_STATUS: dict[type[ServiceError], HTTPStatus] = {
    NotFoundError: HTTPStatus.NOT_FOUND,
    ConflictError: HTTPStatus.CONFLICT,
    UnavailableError: HTTPStatus.SERVICE_UNAVAILABLE,
}


async def _handle_service_error(_: Request, exc: ServiceError) -> JSONResponse:
    return _problem(_SERVICE_ERROR_STATUS[type(exc)], exc.code, exc.detail)


async def _handle_http_exception(_: Request, exc: HTTPException) -> JSONResponse:
    status = HTTPStatus(exc.status_code)
    return _problem(status, status.name.lower(), exc.detail, headers=exc.headers)


async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    # No se devuelve el valor recibido: podría ser la contraseña de una OLT.
    errors = [
        FieldError(field=".".join(str(part) for part in error["loc"]), message=error["msg"])
        for error in exc.errors()
    ]
    return _problem(
        HTTPStatus.UNPROCESSABLE_ENTITY, "validation_error", "La petición no es válida.", errors
    )


async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Error no controlado en %s %s", request.method, request.url.path, exc_info=exc)
    return _problem(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Error interno.")


def register_error_handlers(app: FastAPI) -> None:
    app.exception_handler(ApiError)(_handle_api_error)
    app.exception_handler(ServiceError)(_handle_service_error)
    app.exception_handler(HTTPException)(_handle_http_exception)
    app.exception_handler(RequestValidationError)(_handle_validation_error)
    app.exception_handler(Exception)(_handle_unexpected_error)
