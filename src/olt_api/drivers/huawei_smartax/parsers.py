"""Convierte la salida de Huawei SmartAX en modelos de dominio.

Si el formato no coincide se lanza ``ParseError``: nunca se devuelve una lista
vacía que parezca «no hay ONUs».
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from importlib.resources import files

from textfsm import TextFSM, TextFSMError

from olt_api.drivers.base import (
    Board,
    OltVersion,
    OnuSignal,
    OnuStatus,
    ParseError,
    PonPort,
    UnconfiguredOnu,
)

_TEMPLATES = files(__package__) / "templates"

_ERROR = re.compile(
    r"^\s*(?:%\s*)?(?:Failure\s*:|Unknown command|Parameter error"
    r"|Incomplete command|Too many parameters).*$",
    re.IGNORECASE | re.MULTILINE,
)
# Con el modo interactivo activo, la OLT pide confirmar los parámetros y repite el
# comando antes de responder. Netmiko lo desactiva, pero las capturas manuales lo traen.
_PREAMBLE = re.compile(r"\A\s*(?:\{.*\}:[ \t]*\n\s*)?Command:[ \t]*\n.*\n")
_AUTOFIND_TOTAL = re.compile(r"The number of GPON autofind ONT is (\d+)")


def find_error(output: str) -> str | None:
    """Devuelve la línea de error de la OLT, si la hay."""
    match = _ERROR.search(output)
    return match.group().strip() if match else None


@contextmanager
def _parsing(what: str, output: str) -> Iterator[None]:
    """Convierte un fallo de la plantilla o de un modelo en ``ParseError``."""
    try:
        yield
    except (TextFSMError, ValueError, KeyError) as exc:
        raise ParseError(f"Formato inesperado al leer {what}.", output) from exc


def _rows(template: str, output: str) -> list[dict[str, str]]:
    with (_TEMPLATES / f"{template}.textfsm").open(encoding="utf-8") as file:
        rows: list[dict[str, str]] = TextFSM(file).ParseTextToDicts(_PREAMBLE.sub("", output))
    return rows


def _port(text: str) -> PonPort:
    frame, slot, port = text.split("/")
    return PonPort(frame=int(frame), slot=int(slot), port=int(port))


def _int(text: str) -> int | None:
    return int(text) if text else None


def _float(text: str) -> float | None:
    return float(text) if text else None


def _datetime(text: str) -> datetime | None:
    # Solo ISO: en «05/09/2026» no se puede saber cuál es el mes.
    return datetime.fromisoformat(text) if text else None


def parse_version(output: str) -> OltVersion:
    with _parsing("la versión", output):
        # Sin regla Record, TextFSM emite una sola fila al final, o ninguna si no leyó nada.
        [row] = _rows("version", output)
        if not row["PRODUCT"] or not row["VERSION"]:
            raise ValueError("falta el producto o la versión")
        uptime = None
        if row["DAYS"]:
            uptime = timedelta(
                days=int(row["DAYS"]),
                hours=int(row["HOURS"]),
                minutes=int(row["MINUTES"]),
                seconds=int(row["SECONDS"]),
            )
        return OltVersion(
            product=row["PRODUCT"],
            software_version=row["VERSION"],
            patch=row["PATCH"] or None,
            uptime=uptime,
        )


def parse_boards(output: str) -> list[Board]:
    """Devuelve las ranuras ocupadas."""
    with _parsing("las tarjetas", output):
        boards = [
            Board(
                slot=int(row["SLOT"]),
                name=row["NAME"],
                status=row["STATUS"],
                subtypes=tuple(s for s in (row["SUBTYPE_0"], row["SUBTYPE_1"]) if s),
                online=row["ONLINE"] == "Online" if row["ONLINE"] else None,
            )
            for row in _rows("board", output)
        ]
        if not boards:
            raise ValueError("un chasis encendido tiene al menos la controladora")
        return boards


def parse_unconfigured_onus(output: str) -> list[UnconfiguredOnu]:
    with _parsing("las ONUs sin autorizar", output):
        onus = [
            UnconfiguredOnu(
                port=_port(row["PORT"]),
                serial_number=row["SERIAL"],
                vendor_id=row["VENDOR"] or None,
                model=row["MODEL"] or None,
                software_version=row["SOFTWARE"] or None,
                detected_at=_datetime(row["DETECTED_AT"]),
            )
            for row in _rows("autofind", output)
        ]
        total = _AUTOFIND_TOTAL.search(output)
        if not onus or (total and int(total[1]) != len(onus)):
            raise ValueError("la cantidad de ONUs no coincide con la que informa la OLT")
        return onus


def parse_onu_summary(output: str) -> list[OnuStatus]:
    with _parsing("el estado de las ONUs", output):
        expected: dict[str, int] = {}
        states: dict[tuple[str, str], dict[str, str]] = {}
        onus: list[OnuStatus] = []
        for row in _rows("onu_summary", output):
            key = (row["PORT"], row["ONU_ID"])
            if row["TOTAL"]:
                expected[row["PORT"]] = int(row["TOTAL"])
            elif row["RUN_STATE"]:
                states[key] = row
            elif row["SERIAL"]:
                # KeyError si la ONU no estaba en la primera tabla.
                state = states.pop(key)
                onus.append(
                    OnuStatus.model_validate(
                        {
                            "port": _port(row["PORT"]),
                            "onu_id": int(row["ONU_ID"]),
                            "serial_number": row["SERIAL"],
                            "run_state": state["RUN_STATE"],
                            "model": row["MODEL"] or None,
                            "description": row["DESCRIPTION"] or None,
                            "distance_m": _int(row["DISTANCE"]),
                            "onu_rx_dbm": _float(row["RX"]),
                            "onu_tx_dbm": _float(row["TX"]),
                            "last_up_at": _datetime(state["LAST_UP"]),
                            "last_down_at": _datetime(state["LAST_DOWN"]),
                            "last_down_cause": state["DOWN_CAUSE"] or None,
                        }
                    )
                )
        if not expected or states or sum(expected.values()) != len(onus):
            raise ValueError("la cantidad de ONUs no coincide con la que informa la OLT")
        return onus


def parse_optical_info(output: str, port: PonPort) -> list[OnuSignal]:
    """La tabla no dice de qué puerto es, por eso se recibe. Omite las ONUs apagadas."""
    with _parsing("la señal óptica", output):
        signals = [
            OnuSignal(
                port=port,
                onu_id=int(row["ONU_ID"]),
                onu_rx_dbm=_float(row["ONU_RX"]),
                onu_tx_dbm=_float(row["ONU_TX"]),
                olt_rx_dbm=_float(row["OLT_RX"]),
                temperature_c=_float(row["TEMPERATURE"]),
                voltage_v=_float(row["VOLTAGE"]),
                bias_current_ma=_float(row["CURRENT"]),
                distance_m=_int(row["DISTANCE"]),
            )
            for row in _rows("optical_info", output)
        ]
        if not signals:
            raise ValueError("la tabla no tiene mediciones")
        return signals
