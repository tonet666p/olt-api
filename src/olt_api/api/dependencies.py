"""Dependencias comunes de las rutas."""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Query, Request, Response
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from olt_api.core.security import CredentialCipher, TokenClaims, TokenIssuer
from olt_api.db.models import Job, Role, User
from olt_api.schemas.problem import Problem
from olt_api.schemas.users import TokenRead
from olt_api.services import auth
from olt_api.services.audit import Actor
from olt_api.services.errors import PermissionDeniedError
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


def _get_tokens(request: Request) -> TokenIssuer:
    tokens: TokenIssuer = request.app.state.tokens
    return tokens


SessionDep = Annotated[AsyncSession, Depends(_get_session)]
CipherDep = Annotated[CredentialCipher, Depends(_get_cipher)]
QueueDep = Annotated[JobQueue, Depends(_get_queue)]
TokensDep = Annotated[TokenIssuer, Depends(_get_tokens)]

_bearer = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)

# Cada rol puede todo lo de los anteriores.
_ROLES: tuple[Role, ...] = ("viewer", "operator", "admin")


@dataclass(frozen=True)
class CurrentUser:
    user: User
    actor: Actor


async def _get_current_user(
    request: Request,
    token: Annotated[str | None, Depends(_bearer)],
    session: SessionDep,
    tokens: TokensDep,
) -> CurrentUser:
    user = await auth.get_authenticated_user(session, tokens.read(token) if token else None)
    source_ip = request.client.host if request.client else None
    return CurrentUser(user, Actor(user.id, user.username, source_ip))


def _require(role: Role) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    allowed = _ROLES[_ROLES.index(role) :]

    async def check(current: Annotated[CurrentUser, Depends(_get_current_user)]) -> CurrentUser:
        if current.user.role not in allowed:
            raise PermissionDeniedError(
                "insufficient_role", f"Esta acción necesita el rol {role} o superior."
            )
        return current

    return check


# Toda ruta de la API, salvo el inicio de sesión, recibe una de estas tres.
ViewerDep = Annotated[CurrentUser, Depends(_require("viewer"))]
OperatorDep = Annotated[CurrentUser, Depends(_require("operator"))]
AdminDep = Annotated[CurrentUser, Depends(_require("admin"))]


def token_for(tokens: TokenIssuer, user: User) -> TokenRead:
    token = tokens.issue(TokenClaims(user.id, user.token_version))
    return TokenRead(access_token=token, expires_in=int(tokens.lifetime.total_seconds()))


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
