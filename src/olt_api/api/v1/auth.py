"""Inicio de sesión."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import SecretStr

from olt_api.api.dependencies import SessionDep, TokensDep, problems, token_for
from olt_api.schemas.users import TokenRead
from olt_api.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/token",
    operation_id="create_token",
    summary="Iniciar sesión",
    responses=problems({401: "invalid_credentials", 429: "too_many_attempts"}),
)
async def create_token(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    session: SessionDep,
    tokens: TokensDep,
) -> TokenRead:
    """Envía `username` y `password` como formulario.

    Usa el token en la cabecera `Authorization: Bearer <token>`.
    """
    source_ip = request.client.host if request.client else None
    user = await auth.log_in(session, form.username, SecretStr(form.password), source_ip)
    return token_for(tokens, user)
