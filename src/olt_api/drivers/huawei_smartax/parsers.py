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
    DhcpWan,
    OltVersion,
    OnuConfig,
    OnuSignal,
    OnuStatus,
    ParseError,
    PonPort,
    PppoeWan,
    ServicePort,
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
# Ancho al que puede partir las líneas ``display current-configuration``.
_CONFIG_WIDTH = 130
_SECRET = re.compile(r"(\b(?:password|key|psk)\b).*", re.IGNORECASE)
_CONFIRMATION = re.compile(r"\(y/n\)\s*\[[yn]\]\s*:\s*\Z", re.IGNORECASE)
_ONU_CHANGE = re.compile(
    r"Number of ONTs that can be (?:added|deleted)\s*:\s*\d+,\s*success\s*:\s*1\b"
)
_ONU_POSITION = re.compile(r"PortID\s*:\s*(\d+)\s*,\s*ONTID\s*:\s*(\d+)")
_SERVICE_PORT_TOTAL = re.compile(r"^\s*Total\s*:\s*(\d+)", re.MULTILINE)
_AUTOFIND_TOTAL = re.compile(r"The number of GPON autofind ONT is (\d+)")


def find_error(output: str) -> str | None:
    """Devuelve la línea de error de la OLT, si la hay."""
    match = _ERROR.search(output)
    return match.group().strip() if match else None


def asks_confirmation(output: str) -> bool:
    return _CONFIRMATION.search(output) is not None


def find_unapplied(command: str, output: str) -> str | None:
    """Comprueba que la OLT confirme el alta o la baja, y en la posición pedida.

    Si no pudo, puede responder ``success: 0`` sin ningún mensaje de error.
    """
    if not command.startswith(("ont add ", "ont delete ")):
        return None
    if not _ONU_CHANGE.search(output):
        return "La OLT no confirmó el cambio."
    position = _ONU_POSITION.search(output)
    if command.startswith("ont add ") and (
        position is None or command.split()[2:4] != list(position.groups())
    ):
        return "La OLT no confirmó la posición de la ONU."
    return None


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


def parse_service_ports(output: str, port: PonPort, onu_id: int) -> list[ServicePort]:
    with _parsing("los servicios de la ONU", output):
        services = []
        for row in _rows("service_port", output):
            if (_port(f"{row['CARD']}/{row['PORT']}"), int(row["ONU_ID"])) != (port, onu_id):
                raise ValueError("hay un servicio de otra ONU")
            services.append(
                ServicePort(
                    index=int(row["INDEX"]),
                    vlan=int(row["VLAN"]),
                    gemport=int(row["GEMPORT"]),
                    user_vlan=int(row["FLOW"]) if row["FLOW"].isdigit() else None,
                )
            )
        total = _SERVICE_PORT_TOTAL.search(output)
        if total is None or int(total[1]) != len(services):
            raise ValueError("la cantidad de servicios no coincide con la que informa la OLT")
        return services


def _join_wrapped(output: str) -> list[str]:
    """Une las líneas que la OLT parte al ancho de la pantalla.

    Corta entre palabras, o en medio de una que no cabe. Los comandos empiezan con espacio y
    las continuaciones no, pero estas pueden parecer un separador: una contraseña cifrada
    puede seguir con «#» o «[».
    """
    lines = [""]
    previous = ""
    for line in output.splitlines():
        first_word = line.split(" ", 1)[0]
        # Una línea más larga que el ancho indica que esta sesión no las parte.
        wrapped = (
            bool(first_word)
            and line != "#"
            and len(previous) <= _CONFIG_WIDTH < len(previous) + len(first_word)
        )
        if wrapped:
            lines[-1] += line
        elif not line.strip() or line.startswith(("#", "[")) or line == "return":
            lines.append("")
        elif line.startswith(" ") or not lines[-1]:
            lines.append(line)
        else:
            raise ValueError("continuación inesperada")
        previous = line
    return lines


def parse_onu_config(output: str, port: PonPort, onu_id: int) -> OnuConfig:
    """Lee los comandos que crean la ONU. Falla ante cualquier línea que no se reconozca.

    Las contraseñas se ocultan: esos comandos sirven para consultar, no para reenviarlos.
    """
    with _parsing("la configuración de la ONU", output):
        lines = _join_wrapped(_PREAMBLE.sub("", output))
        position = re.escape(f"{port.port} {onu_id}")
        onu = re.compile(rf"ont [a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)* {position}(?: [ -~]+)?")
        service = re.compile(rf"service-port (\d+) vlan \d+ gpon {port} ont {onu_id} [\w ./-]+")
        wan = re.compile(
            rf"ont ipconfig {position}(?: ip-index \d+)? (?:(dhcp) vlan (\d+)\b.*"
            r'|pppoe vlan (\d+)\b.* username "?([^" ]+)"? password .*)'
        )
        connection: PppoeWan | DhcpWan | None = None
        commands: list[str] = []
        service_ports: dict[int, str] = {}
        for command in (line.strip() for line in lines):
            if match := service.fullmatch(command):
                service_ports[int(match[1])] = command
            elif onu.fullmatch(command) or command == f"interface gpon {port.frame}/{port.slot}":
                if match := wan.fullmatch(command):
                    if match[1]:
                        connection = DhcpWan(vlan=int(match[2]))
                    else:
                        connection = PppoeWan(vlan=int(match[3]), username=match[4])
                commands.append(_SECRET.sub(r"\1 ******", command))
            elif command and not command.startswith("<"):
                raise ValueError("línea de configuración desconocida")
        if not any(command.startswith("ont add ") for command in commands):
            raise ValueError("falta el alta de la ONU")
        return OnuConfig(
            commands=(*commands, *service_ports.values()),
            service_ports=service_ports,
            wan=connection,
        )
