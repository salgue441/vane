from collections.abc import Callable

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.sessions import SessionStatus, SessionType, SessionV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = ["starts_at", "scheduled_laps"]
SESSION_TYPES = [
    "R",
    "SR",
    "Q1",
    "Q2",
    "Q3",
    "QB",
    "QA",
    "QO",
    "SQ1",
    "SQ2",
    "SQ3",
    "FP1",
    "FP2",
    "FP3",
]


def test_valid_session_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("sessions", make_payload("sessions"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, SessionV1)
    assert result.record.type is SessionType.R
    assert result.record.status is SessionStatus.FINISHED


def test_session_type_enum_has_exactly_the_source_types() -> None:
    assert [member.value for member in SessionType] == SESSION_TYPES


@pytest.mark.parametrize("session_type", SESSION_TYPES)
def test_every_source_session_type_is_accepted(
    make_payload: Build, validate: Validate, session_type: str
) -> None:
    assert isinstance(validate("sessions", make_payload("sessions", type=session_type)), Valid)


@pytest.mark.parametrize("status", ["scheduled", "live", "finished"])
def test_every_status_is_accepted(make_payload: Build, validate: Validate, status: str) -> None:
    assert isinstance(validate("sessions", make_payload("sessions", status=status)), Valid)


@pytest.mark.parametrize(("column", "value"), [("type", "XX"), ("status", "cancelled")])
def test_unknown_enum_value_is_rejected(
    make_payload: Build, validate: Validate, column: str, value: str
) -> None:
    result = validate("sessions", make_payload("sessions", **{column: value}))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert column in result.detail


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    assert isinstance(validate("sessions", make_payload("sessions", **{column: None})), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("sessions")
    del payload[column]

    result = validate("sessions", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("sessions", make_payload("sessions", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD


def test_naive_start_time_is_rejected(make_payload: Build, validate: Validate) -> None:
    result = validate("sessions", make_payload("sessions", starts_at="2024-07-07T14:00:00"))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_number_zero_marks_an_unnumbered_session(
    make_payload: Build, validate: Validate
) -> None:
    assert isinstance(validate("sessions", make_payload("sessions", number=0)), Valid)


@pytest.mark.parametrize(("column", "value"), [("number", -1), ("scheduled_laps", 0)])
def test_counts_must_be_in_range(
    make_payload: Build, validate: Validate, column: str, value: int
) -> None:
    result = validate("sessions", make_payload("sessions", **{column: value}))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
