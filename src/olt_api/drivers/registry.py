"""Elige el driver de cada plataforma y ejecuta lecturas con él."""

from collections.abc import Callable

from olt_api.drivers.base import CliSession, OltDriver
from olt_api.drivers.huawei_smartax import driver as huawei_smartax
from olt_api.drivers.session import CommandLog, ConnectionParams, read_with_retries

DRIVERS: dict[str, Callable[[CliSession], OltDriver]] = {
    huawei_smartax.DEVICE_TYPE: huawei_smartax.HuaweiSmartAxDriver,
}


def read_olt[T](
    params: ConnectionParams, operation: Callable[[OltDriver], T], on_command: CommandLog
) -> T:
    """Abre una sesión, ejecuta la lectura y la cierra. Es síncrona."""
    driver = DRIVERS[params.device_type]
    return read_with_retries(params, lambda session: operation(driver(session)), on_command)
