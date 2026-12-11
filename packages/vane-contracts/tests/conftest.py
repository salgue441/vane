"""Shared fixtures: valid JSON-typed payloads for every stream."""

from collections.abc import Callable
from copy import deepcopy

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid, Violation

type Payload = dict[str, object]
type PayloadBuilder = Callable[..., Payload]
type Validator = Callable[[str, Payload], Valid | Violation]

_UUID_A = "11111111-1111-4111-8111-111111111111"
_UUID_B = "22222222-2222-4222-8222-222222222222"
_UUID_C = "33333333-3333-4333-8333-333333333333"
_UUID_D = "44444444-4444-4444-8444-444444444444"

_COMMON: Payload = {
    "id": _UUID_A,
    "source_ref": "src-1",
    "created_at": "2026-12-10T10:00:00Z",
    "updated_at": "2026-12-10T10:00:01+00:00",
}

_PAYLOADS: dict[str, Payload] = {
    "circuits": {
        "reference": "silverstone",
        "name": "Silverstone Circuit",
        "locality": "Silverstone",
        "country": "UK",
        "country_code": "GB",
    },
    "drivers": {
        "reference": "hamilton",
        "forename": "Lewis",
        "surname": "Hamilton",
        "abbreviation": "HAM",
        "nationality": "British",
        "permanent_number": 44,
        "date_of_birth": "1985-01-07",
    },
    "teams": {
        "reference": "mclaren",
        "name": "McLaren",
        "nationality": "British",
    },
    "seasons": {
        "year": 2024,
    },
    "rounds": {
        "season_id": "22222222-2222-4222-8222-222222222222",
        "circuit_id": "33333333-3333-4333-8333-333333333333",
        "number": 1,
        "name": "British Grand Prix",
        "race_date": "2024-07-07",
        "is_cancelled": False,
    },
    "sessions": {
        "round_id": "22222222-2222-4222-8222-222222222222",
        "type": "R",
        "number": 1,
        "starts_at": "2024-07-07T14:00:00Z",
        "scheduled_laps": 52,
        "status": "finished",
    },
    "session_entries": {
        "session_id": "22222222-2222-4222-8222-222222222222",
        "driver_id": "33333333-3333-4333-8333-333333333333",
        "team_id": "44444444-4444-4444-8444-444444444444",
        "car_number": 44,
        "grid": 2,
        "position": 1,
        "is_classified": True,
        "status": "finished",
        "points": "25.00",
        "time_ms": 5_400_000,
        "laps_completed": 52,
        "fastest_lap_rank": 3,
        "is_final": True,
    },
    "laps": {
        "session_entry_id": "22222222-2222-4222-8222-222222222222",
        "lap_number": 12,
        "position": 3,
        "lap_time_ms": 91_234,
        "is_deleted": False,
    },
    "pit_stops": {
        "session_entry_id": "22222222-2222-4222-8222-222222222222",
        "lap_number": 18,
        "stop_number": 1,
        "duration_ms": 22_500,
        "local_time": "14:32:10",
    },
    "reference_driver_standings": {
        "season_id": "22222222-2222-4222-8222-222222222222",
        "round_id": "33333333-3333-4333-8333-333333333333",
        "driver_id": "44444444-4444-4444-8444-444444444444",
        "points": "437.50",
        "position": 1,
        "wins": 9,
    },
    "reference_team_standings": {
        "season_id": "22222222-2222-4222-8222-222222222222",
        "round_id": "33333333-3333-4333-8333-333333333333",
        "team_id": "44444444-4444-4444-8444-444444444444",
        "points": "437.50",
        "position": 1,
        "wins": 9,
    },
    "stints": {
        "session_entry_id": "22222222-2222-4222-8222-222222222222",
        "stint_number": 1,
        "compound": "SOFT",
        "lap_start": 1,
        "lap_end": 17,
        "tyre_age_at_start": 3,
    },
    "race_control_messages": {
        "session_id": "22222222-2222-4222-8222-222222222222",
        "recorded_at": "2024-03-09T17:14:05+00:00",
        "category": "SafetyCar",
        "message": "SAFETY CAR DEPLOYED",
        "flag": None,
        "scope": None,
        "sector": None,
        "driver_number": None,
        "lap_number": 7,
    },
    "weather_samples": {
        "session_id": "22222222-2222-4222-8222-222222222222",
        "recorded_at": "2024-03-09T17:14:05.123000+00:00",
        "air_temperature_c": "25.80",
        "track_temperature_c": "35.10",
        "humidity_pct": "48.00",
        "pressure_mbar": "1011.20",
        "rainfall": False,
        "wind_direction_deg": 211,
        "wind_speed_mps": "2.60",
    },
}


@pytest.fixture(scope="session")
def stream_names() -> tuple[str, ...]:
    """Names of every stream that has a sample payload."""
    return tuple(_PAYLOADS)


@pytest.fixture(scope="session")
def make_payload() -> PayloadBuilder:
    """Build a fresh valid payload for a stream, with field overrides."""

    def build(stream: str, **overrides: object) -> Payload:
        return {**deepcopy(_COMMON), **deepcopy(_PAYLOADS[stream]), **overrides}

    return build


@pytest.fixture(scope="session")
def validate() -> Validator:
    """Validate a payload against the default registry."""
    registry = default_registry()

    def run(stream: str, payload: Payload) -> Valid | Violation:
        return registry.validate(stream, payload)

    return run
