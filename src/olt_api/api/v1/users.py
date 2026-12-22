"""Cuentas de la API. La propia la ve cualquiera; las demás, solo un administrador."""

from http import HTTPStatus

from fastapi import APIRouter, Response

from olt_api.api.dependencies import (
    AdminDep,
    Limit,
    Offset,
    SessionDep,
    TokensDep,
    ViewerDep,
    problems,
    token_for,
)
from olt_api.db import repositories
from olt_api.schemas.page import Page
from olt_api.schemas.users import PasswordChange, TokenRead, UserCreate, UserRead, UserUpdate
from olt_api.services import users

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", operation_id="get_me", summary="Ver mi cuenta")
async def get_me(current: ViewerDep) -> UserRead:
    return UserRead.model_validate(current.user)


@router.put(
    "/me/password",
    operation_id="change_my_password",
    summary="Cambiar mi contraseña",
    responses=problems({403: "current_password_invalid", 429: "too_many_attempts"}),
)
async def change_my_password(
    data: PasswordChange, current: ViewerDep, session: SessionDep, tokens: TokensDep
) -> TokenRead:
    """Cierra todas mis sesiones y devuelve un token nuevo para continuar en esta."""
    user = await users.change_own_password(
        session, current.actor, current.user, data.current_password, data.new_password
    )
    return token_for(tokens, user)


@router.get("", operation_id="list_users", summary="Listar usuarios")
async def list_users(
    _: AdminDep, session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> Page[UserRead]:
    items, total = await repositories.list_users(session, limit, offset)
    return Page(
        items=[UserRead.model_validate(user) for user in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    operation_id="create_user",
    summary="Crear un usuario",
    status_code=HTTPStatus.CREATED,
    responses=problems({409: "username_taken"}),
)
async def create_user(
    data: UserCreate, current: AdminDep, session: SessionDep, response: Response
) -> UserRead:
    user = await users.create_user(session, current.actor, data)
    response.headers["Location"] = f"/api/v1/users/{user.id}"
    return UserRead.model_validate(user)


@router.get(
    "/{user_id}",
    operation_id="get_user",
    summary="Ver un usuario",
    responses=problems({404: "user_not_found"}),
)
async def get_user(user_id: int, _: AdminDep, session: SessionDep) -> UserRead:
    return UserRead.model_validate(await users.get_user(session, user_id))


@router.patch(
    "/{user_id}",
    operation_id="update_user",
    summary="Cambiar rol, contraseña o estado de un usuario",
    responses=problems({404: "user_not_found", 409: "last_admin"}),
)
async def update_user(
    user_id: int, data: UserUpdate, current: AdminDep, session: SessionDep
) -> UserRead:
    """Las cuentas se desactivan en lugar de borrarse, para conservar su historial."""
    return UserRead.model_validate(await users.update_user(session, current.actor, user_id, data))
