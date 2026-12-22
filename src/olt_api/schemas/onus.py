"""Salida de ONUs autorizadas y sin autorizar."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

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
