"""The contracts shipped with Vane."""

from vane_contracts.domain.registry import ContractRegistry
from vane_contracts.streams.circuits import CircuitV1
from vane_contracts.streams.drivers import DriverV1
from vane_contracts.streams.laps import LapV1
from vane_contracts.streams.pit_stops import PitStopV1
from vane_contracts.streams.race_control_messages import RaceControlMessageV1
from vane_contracts.streams.reference_driver_standings import DriverStandingV1
from vane_contracts.streams.reference_team_standings import TeamStandingV1
from vane_contracts.streams.rounds import RoundV1
from vane_contracts.streams.seasons import SeasonV1
from vane_contracts.streams.session_entries import SessionEntryV1
from vane_contracts.streams.sessions import SessionV1
from vane_contracts.streams.stints import StintV1
from vane_contracts.streams.teams import TeamV1
from vane_contracts.streams.telemetry import CarPositionV1, CarTelemetryV1
from vane_contracts.streams.weather_samples import WeatherSampleV1


def default_registry() -> ContractRegistry:
    """Build a registry holding every contract Vane ships.

    Returns:
        A new registry with every stream at version 1.

    """
    registry = ContractRegistry()
    registry.register("circuits", 1, CircuitV1)
    registry.register("drivers", 1, DriverV1)
    registry.register("laps", 1, LapV1)
    registry.register("teams", 1, TeamV1)
    registry.register("seasons", 1, SeasonV1)
    registry.register("rounds", 1, RoundV1)
    registry.register("sessions", 1, SessionV1)
    registry.register("session_entries", 1, SessionEntryV1)
    registry.register("pit_stops", 1, PitStopV1)
    registry.register("reference_driver_standings", 1, DriverStandingV1)
    registry.register("reference_team_standings", 1, TeamStandingV1)
    registry.register("stints", 1, StintV1)
    registry.register("race_control_messages", 1, RaceControlMessageV1)
    registry.register("weather_samples", 1, WeatherSampleV1)
    registry.register("telemetry_car", 1, CarTelemetryV1)
    registry.register("telemetry_position", 1, CarPositionV1)
    return registry
