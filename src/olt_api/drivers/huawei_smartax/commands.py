"""Comandos de lectura de Huawei SmartAX.

La procedencia de cada uno está en ``tests/fixtures/huawei_smartax/README.md``.
"""

from olt_api.drivers.base import PonPort


def display_version() -> str:
    return "display version"


def display_boards(frame: int) -> str:
    return f"display board {frame}"


def display_autofind() -> str:
    return "display ont autofind all"


def display_onu_summary(port: PonPort) -> str:
    return f"display ont info summary {port}"


def enter_gpon_interface(port: PonPort) -> str:
    return f"interface gpon {port.frame}/{port.slot}"


def display_optical_info(port: PonPort) -> str:
    """Solo existe dentro de la interfaz GPON de la tarjeta."""
    return f"display ont optical-info {port.port} all"
