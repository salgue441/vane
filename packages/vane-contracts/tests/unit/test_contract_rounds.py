from collections.abc import Callable

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.rounds import RoundV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]


def test_valid_round_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("rounds", make_payload("rounds"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, RoundV1)
    assert result.record.number == 1


def test_race_date_accepts_null(make_payload: Build, validate: Validate) -> None:
    assert isinstance(validate("rounds", make_payload("rounds", race_date=None)), Valid)


def test_missing_race_date_is_a_violation(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("rounds")
    del payload["race_date"]

    result = validate("rounds", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("rounds", make_payload("rounds", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD


@pytest.mark.parametrize("number", [0, -1])
def test_round_number_must_be_positive(
    make_payload: Build, validate: Validate, number: int
) -> None:
    result = validate("rounds", make_payload("rounds", number=number))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


@pytest.mark.parametrize("column", ["season_id", "circuit_id"])
def test_foreign_keys_must_be_uuids(make_payload: Build, validate: Validate, column: str) -> None:
    result = validate("rounds", make_payload("rounds", **{column: "not-a-uuid"}))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_cancelled_flag_must_be_a_boolean(make_payload: Build, validate: Validate) -> None:
    result = validate("rounds", make_payload("rounds", is_cancelled="false"))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
