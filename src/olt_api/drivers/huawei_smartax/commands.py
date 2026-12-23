"""Comandos de Huawei SmartAX.

La procedencia de cada uno está en ``tests/fixtures/huawei_smartax/README.md``.
"""

from olt_api.drivers.base import OnuProvision, OnuRemoval, OnuService, PonPort, WritePlan

SAVE = "save"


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


def display_service_ports(port: PonPort, onu_id: int) -> str:
    return f"display service-port port {port} ont {onu_id}"


def display_onu_config(port: PonPort, onu_id: int) -> str:
    return f"display current-configuration ont {port} {onu_id}"


def add_onu(onu: OnuProvision) -> str:
    return (
        f'ont add {onu.port.port} {onu.onu_id} sn-auth "{onu.serial_number}" omci'
        f" ont-lineprofile-id {onu.line_profile_id} ont-srvprofile-id {onu.service_profile_id}"
        f' desc "{onu.description}"'
    )


def delete_onu(port: PonPort, onu_id: int) -> str:
    return f"ont delete {port.port} {onu_id}"


def add_service_port(port: PonPort, onu_id: int, service: OnuService) -> str:
    command = (
        f"service-port vlan {service.vlan} gpon {port} ont {onu_id} gemport {service.gemport}"
        f" multi-service user-vlan {service.user_vlan} tag-transform translate"
    )
    # Para la OLT, "inbound" es lo que entra desde la ONU.
    if service.upstream_traffic_table is not None:
        command += f" inbound traffic-table index {service.upstream_traffic_table}"
    if service.downstream_traffic_table is not None:
        command += f" outbound traffic-table index {service.downstream_traffic_table}"
    return command


def delete_service_ports(port: PonPort, onu_id: int) -> str:
    """Quita todos los servicios de la ONU. La OLT pide confirmarlo."""
    return f"undo service-port port {port} ont {onu_id}"


def plan_provision(onu: OnuProvision) -> WritePlan:
    return WritePlan(
        commands=(
            enter_gpon_interface(onu.port),
            add_onu(onu),
            "quit",
            *(add_service_port(onu.port, onu.onu_id, service) for service in onu.services),
        ),
        save=SAVE,
        rollback=_removal(onu.port, onu.onu_id),
    )


def plan_removal(onu: OnuRemoval) -> WritePlan:
    return WritePlan(commands=_removal(onu.port, onu.onu_id), save=SAVE, rollback=None)


def _removal(port: PonPort, onu_id: int) -> tuple[str, ...]:
    # La OLT no deja borrar una ONU que todavía tiene servicios.
    return (
        delete_service_ports(port, onu_id),
        enter_gpon_interface(port),
        delete_onu(port, onu_id),
        "quit",
    )
