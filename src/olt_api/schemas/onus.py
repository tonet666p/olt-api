"""Salida de ONUs autorizadas y sin autorizar."""

import re
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SecretStr,
    field_validator,
    model_validator,
)

from olt_api.drivers.base import (
    PPPOE_PASSWORD_PATTERN,
    Description,
    DhcpWan,
    OnuService,
    PppoeUsername,
    PppoeWan,
    ProfileId,
    SerialNumber,
    TrafficTable,
    VlanId,
    WritePlan,
)

_SIGNAL_EXAMPLE: dict[str, JsonValue] = {
    "onu_rx_dbm": -20.0,
    "onu_tx_dbm": 1.86,
    "olt_rx_dbm": -24.95,
    "temperature_c": 45,
    "voltage_v": 3.34,
    "bias_current_ma": 5,
    "distance_m": 503,
    "last_synced_at": "2026-12-22T21:31:00Z",
}


class SignalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, json_schema_extra={"example": _SIGNAL_EXAMPLE})

    onu_rx_dbm: float | None = Field(description="Potencia que recibe la ONU.")
    onu_tx_dbm: float | None = Field(description="Potencia que emite la ONU.")
    olt_rx_dbm: float | None = Field(description="Potencia de la ONU que recibe la OLT.")
    temperature_c: float | None
    voltage_v: float | None
    bias_current_ma: float | None
    distance_m: int | None
    last_synced_at: datetime


class OnuRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 15,
                "olt_id": 1,
                "serial_number": "4857544300000003",
                "frame": 0,
                "slot": 1,
                "port": 0,
                "onu_id": 2,
                "run_state": "online",
                "model": "EG8041V5",
                "description": "clientedos_zone_VLAN_",
                "distance_m": 503,
                "onu_rx_dbm": -20.08,
                "onu_tx_dbm": 1.94,
                "last_up_at": "2026-12-21T18:55:42",
                "last_down_at": "2026-12-21T18:55:04",
                "last_down_cause": "dying-gasp",
                "last_synced_at": "2026-12-22T21:30:00Z",
                "signal": _SIGNAL_EXAMPLE,
            }
        },
    )

    id: int = Field(description="Identificador en la API. No cambia si la ONU cambia de puerto.")
    olt_id: int
    serial_number: str
    frame: int
    slot: int
    port: int
    onu_id: int = Field(description="Número de la ONU dentro del puerto. Puede cambiar.")
    run_state: Literal["online", "offline"]
    model: str | None
    description: str | None = Field(description="La OLT puede devolverla cortada.")
    distance_m: int | None
    onu_rx_dbm: float | None
    onu_tx_dbm: float | None
    last_up_at: datetime | None = Field(description="Hora local de la OLT, sin zona horaria.")
    last_down_at: datetime | None = Field(description="Hora local de la OLT, sin zona horaria.")
    last_down_cause: str | None
    last_synced_at: datetime
    signal: SignalRead | None = Field(description="Última medición pedida; nula si no hay.")


class UnconfiguredOnuRead(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "serial_number": "48575443A1B2C3D4",
                "frame": 0,
                "slot": 3,
                "port": 9,
                "vendor_id": "HWTC",
                "model": "EG8145V5",
                "software_version": "V5R019C10S350",
                "detected_at": "2026-12-22T16:32:24Z",
                "last_synced_at": "2026-12-22T21:30:00Z",
            }
        },
    )

    serial_number: str
    frame: int
    slot: int
    port: int
    vendor_id: str | None
    model: str | None
    software_version: str | None
    detected_at: datetime | None
    last_synced_at: datetime


class OnuServiceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vlan: VlanId = Field(description="VLAN en la red del operador.")
    user_vlan: VlanId | None = Field(
        default=None, description="VLAN con la que llega de la ONU. Si falta, la misma `vlan`."
    )
    gemport: int = Field(ge=0, le=1023, description="El que asigna el perfil de línea.")
    upstream_traffic_table: TrafficTable | None = Field(
        default=None, description="Tabla de la OLT que limita la subida. Si falta, no se limita."
    )
    downstream_traffic_table: TrafficTable | None = Field(
        default=None, description="Tabla de la OLT que limita la bajada. Si falta, no se limita."
    )

    def to_domain(self) -> OnuService:
        return OnuService.model_validate(
            {**self.model_dump(), "user_vlan": self.user_vlan or self.vlan}
        )


class _WanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vlan: VlanId | None = Field(
        default=None,
        description="Una `user_vlan` de `services`. Si falta, la del primer servicio.",
    )
    lan_ports: int = Field(
        default=4, ge=0, le=8, description="Puertos Ethernet de la ONU que reparten Internet."
    )


class PppoeWanCreate(_WanCreate):
    """La ONU inicia la conexión con usuario y contraseña."""

    mode: Literal["pppoe"]
    username: PppoeUsername
    password: SecretStr = Field(
        min_length=1,
        max_length=64,
        description="Sin espacios, comillas, `?` ni barra invertida. Nunca se devuelve: la vista "
        "previa y la auditoría muestran `******`.",
    )

    @field_validator("password")
    @classmethod
    def _check_password(cls, password: SecretStr) -> SecretStr:
        if not re.fullmatch(PPPOE_PASSWORD_PATTERN, password.get_secret_value()):
            raise ValueError("tiene caracteres que la OLT no admite")
        return password

    def to_domain(self, vlan: int) -> PppoeWan:
        return PppoeWan(vlan=vlan, username=self.username)


class DhcpWanCreate(_WanCreate):
    """La ONU recibe su IP por DHCP (IPoE)."""

    mode: Literal["dhcp"]

    def to_domain(self, vlan: int) -> DhcpWan:
        return DhcpWan(vlan=vlan)


class OnuCreate(BaseModel):
    """El puerto sale de donde la OLT detectó la ONU, y la posición es la primera libre."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "olt_id": 1,
                "serial_number": "48575443A1B2C3D4",
                "description": "cliente-prueba",
                "line_profile_id": 10,
                "service_profile_id": 10,
                "services": [{"vlan": 110, "gemport": 1}],
                "wan": {"mode": "pppoe", "username": "cliente1", "password": "cambiar-esto"},
            }
        },
    )

    olt_id: int
    serial_number: SerialNumber = Field(description="Una de las ONUs detectadas sin autorizar.")
    description: Description = Field(
        description="Hasta 64 letras sin acento, números, espacios y `_ . , / ( ) + : -`."
    )
    line_profile_id: ProfileId = Field(description="Perfil de línea que ya existe en la OLT.")
    service_profile_id: ProfileId = Field(description="Perfil de servicio que ya existe en la OLT.")
    services: list[OnuServiceCreate] = Field(min_length=1, max_length=8)
    wan: Annotated[PppoeWanCreate | DhcpWanCreate, Field(discriminator="mode")] | None = Field(
        default=None,
        description="Cómo se conecta la ONU a Internet. Nulo si hace de puente o se configura "
        "en el equipo.",
    )

    @property
    def wan_vlan(self) -> int:
        first = self.services[0]
        return (self.wan and self.wan.vlan) or first.user_vlan or first.vlan

    @model_validator(mode="after")
    def _check_services(self) -> Self:
        flows = {(s.gemport, s.user_vlan or s.vlan) for s in self.services}
        if len(flows) != len(self.services):
            raise ValueError("hay dos servicios con el mismo gemport y la misma user_vlan")
        if self.wan and self.wan_vlan not in {s.user_vlan or s.vlan for s in self.services}:
            raise ValueError("la vlan de wan no es la user_vlan de ningún servicio")
        return self


class WritePlanRead(BaseModel):
    """Vista previa: no se envió nada a la OLT."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "commands": [
                    "undo service-port port 0/3/9 ont 5",
                    "interface gpon 0/3",
                    "ont delete 9 5",
                    "quit",
                    "save",
                ],
                "rollback": None,
            }
        }
    )

    commands: list[str] = Field(
        description="En orden. El último guarda la configuración y solo se envía tras verificar."
    )
    rollback: list[str] | None = Field(
        description="Lo que se enviaría si algo falla. En una baja es nulo: se repone la "
        "configuración que la OLT tenga en ese momento."
    )

    @classmethod
    def from_plan(cls, plan: WritePlan) -> Self:
        rollback = None if plan.rollback is None else list(plan.rollback)
        return cls(commands=[*plan.commands, plan.save], rollback=rollback)
