"""Entrada y salida del inventario de OLTs. La contraseña solo entra: nunca se devuelve."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Host = Annotated[
    str,
    StringConstraints(max_length=253, pattern=r"^[A-Za-z0-9:]([A-Za-z0-9.:-]*[A-Za-z0-9:])?$"),
    Field(description="Nombre o dirección IP para la conexión SSH."),
]
TcpPort = Annotated[int, Field(ge=1, le=65535)]
Username = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=200)]
Platform = Literal["huawei_smartax"]


class OltCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "name": "OLT Centro",
                "platform": "huawei_smartax",
                "host": "192.0.2.10",
                "port": 22,
                "username": "api",
                "password": "cambiar-esto",
            }
        },
    )

    name: Name
    platform: Platform
    host: Host
    port: TcpPort = 22
    username: Username
    password: Password


class OltUpdate(BaseModel):
    """Solo cambian los campos enviados."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"example": {"name": "OLT Centro 2"}}
    )

    name: Name | None = None
    host: Host | None = None
    port: TcpPort | None = None
    username: Username | None = None
    password: Password | None = None
    write_enabled: bool | None = Field(
        default=None, description="Permite dar de alta y de baja ONUs en esta OLT."
    )

    @model_validator(mode="after")
    def _reject_nulls(self) -> Self:
        if nulls := sorted(name for name in self.model_fields_set if getattr(self, name) is None):
            raise ValueError(f"no pueden ser nulos: {', '.join(nulls)}")
        return self


class OltRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "name": "OLT Centro",
                "platform": "huawei_smartax",
                "host": "192.0.2.10",
                "port": 22,
                "username": "api",
                "write_enabled": False,
                "product": "MA5800-X7",
                "software_version": "MA5800V100R018C00",
                "patch": "SPH613",
                "created_at": "2026-12-22T21:00:00Z",
                "last_synced_at": "2026-12-22T21:30:00Z",
            }
        },
    )

    id: int
    name: str
    platform: Platform
    host: str
    port: int
    username: str
    write_enabled: bool = Field(description="Si admite altas y bajas de ONUs.")
    product: str | None
    software_version: str | None
    patch: str | None
    created_at: datetime
    last_synced_at: datetime | None = Field(description="Nulo si nunca se sincronizó.")
