from collections.abc import Callable

import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid, Violation, ViolationReason

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

STREAMS = [
    "circuits",
    "drivers",
    "teams",
    "seasons",
    "rounds",
    "sessions",
    "session_entries",
    "laps",
    "pit_stops",
    "reference_driver_standings",
    "reference_team_standings",
    "stints",
    "race_control_messages",
    "weather_samples",
]
TELEMETRY_STREAMS = ["telemetry_car", "telemetry_position"]


def _violation(validate: Validate, stream: str, payload: Payload) -> Violation:
    result = validate(stream, payload)
    assert isinstance(result, Violation)
    return result


def test_default_registry_holds_exactly_the_operational_and_telemetry_streams() -> None:
    assert default_registry().streams() == frozenset(STREAMS + TELEMETRY_STREAMS)


def test_fixtures_cover_every_stream(stream_names: tuple[str, ...]) -> None:
    assert sorted(stream_names) == sorted(STREAMS)


@pytest.mark.parametrize("stream", STREAMS)
def test_every_stream_is_served_at_version_one(stream: str) -> None:
    assert default_registry().latest(stream) == 1


@pytest.mark.parametrize("stream", STREAMS)
def test_valid_payload_passes(make_payload: Build, validate: Validate, stream: str) -> None:
    result = validate(stream, make_payload(stream))

    assert isinstance(result, Valid)
    assert result.version == 1


@pytest.mark.parametrize("stream", STREAMS)
@pytest.mark.parametrize("column", ["created_at", "updated_at"])
def test_naive_datetime_is_rejected(
    make_payload: Build, validate: Validate, stream: str, column: str
) -> None:
    result = _violation(validate, stream, make_payload(stream, **{column: "2026-12-10T10:00:00"}))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


@pytest.mark.parametrize("stream", STREAMS)
def test_empty_source_ref_is_rejected(make_payload: Build, validate: Validate, stream: str) -> None:
    result = _violation(validate, stream, make_payload(stream, source_ref=""))

    assert result.reason is ViolationReason.INVALID_VALUE
    assert "source_ref" in result.detail


@pytest.mark.parametrize("stream", STREAMS)
@pytest.mark.parametrize("column", ["id", "source_ref", "created_at", "updated_at"])
def test_missing_common_column_is_a_violation(
    make_payload: Build, validate: Validate, stream: str, column: str
) -> None:
    payload = make_payload(stream)
    del payload[column]

    assert _violation(validate, stream, payload).reason is ViolationReason.MISSING_FIELD


@pytest.mark.parametrize("stream", STREAMS)
def test_non_uuid_id_is_rejected(make_payload: Build, validate: Validate, stream: str) -> None:
    result = _violation(validate, stream, make_payload(stream, id="nope"))

    assert result.reason is ViolationReason.INVALID_VALUE


@pytest.mark.parametrize("stream", STREAMS)
def test_unknown_column_is_a_violation(
    make_payload: Build, validate: Validate, stream: str
) -> None:
    result = _violation(validate, stream, make_payload(stream, surprise=1))

    assert result.reason is ViolationReason.UNKNOWN_FIELD
