"""The contracts shipped with Vane."""

from vane_contracts.domain.registry import ContractRegistry
from vane_contracts.streams.circuits import CircuitV1
from vane_contracts.streams.drivers import DriverV1
from vane_contracts.streams.laps import LapV1


def default_registry() -> ContractRegistry:
    """Build a registry holding every contract Vane ships.

    Returns:
        A new registry with the laps stream at version 1.

    """
    registry = ContractRegistry()
    registry.register("circuits", 1, CircuitV1)
    registry.register("drivers", 1, DriverV1)
    registry.register("laps", 1, LapV1)
    return registry
