"""Entrada y salida de usuarios e inicio de sesión. Las contraseñas solo entran."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

# Vale antes y después de pasar a minúsculas. Admite direcciones de correo.
USERNAME_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._@+-]{2,99}"

Role = Literal["viewer", "operator", "admin"]
Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=f"^{USERNAME_PATTERN}$"),
    AfterValidator(str.lower),
    Field(description="No distingue mayúsculas. Puede ser un correo."),
]
NewPassword = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class TokenRead(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {"access_token": "eyJhbGciOi...", "token_type": "bearer", "expires_in": 3600}
        }
    )

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int = Field(description="Segundos hasta que haya que iniciar sesión de nuevo.")


class PasswordChange(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "current_password": "la-contraseña-actual",
                "new_password": "una-contraseña-nueva",
            }
        },
    )

    current_password: SecretStr
    new_password: NewPassword


class UserCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {"username": "ana", "role": "operator", "password": "una-contraseña-larga"}
        },
    )

    username: Username
    role: Role
    password: NewPassword


class UserUpdate(BaseModel):
    """Solo cambian los campos enviados."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"is_active": False}})

    role: Role | None = None
    is_active: bool | None = Field(
        default=None, description="Al desactivar la cuenta se cierran sus sesiones."
    )
    password: NewPassword | None = Field(
        default=None, description="Al cambiarla se cierran las sesiones de la cuenta."
    )

    @model_validator(mode="after")
    def _reject_nulls(self) -> Self:
        if nulls := sorted(name for name in self.model_fields_set if getattr(self, name) is None):
            raise ValueError(f"no pueden ser nulos: {', '.join(nulls)}")
        return self


class UserRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 2,
                "username": "ana",
                "role": "operator",
                "is_active": True,
                "created_at": "2026-12-22T21:00:00Z",
            }
        },
    )

    id: int
    username: str
    role: Role
    is_active: bool
    created_at: datetime
