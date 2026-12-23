"""Elige quién genera los comandos de cada plataforma. No importa Netmiko: lo usa la API."""

from olt_api.drivers.base import OnuPlanner
from olt_api.drivers.huawei_smartax import commands as huawei_smartax

PLANNERS: dict[str, OnuPlanner] = {"huawei_smartax": huawei_smartax}
