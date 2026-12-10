from collections.abc import Callable

import pytest

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.circuits import CircuitV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]

NULLABLE = ["locality", "country", "country_code"]


def test_valid_circuit_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("circuits", make_payload("circuits"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, CircuitV1)
    assert result.record.reference == "silverstone"


@pytest.mark.parametrize("column", NULLABLE)
def test_nullable_columns_accept_null(make_payload: Build, validate: Validate, column: str) -> None:
    assert isinstance(validate("circuits", make_payload("circuits", **{column: None})), Valid)


@pytest.mark.parametrize("column", NULLABLE)
def test_missing_nullable_column_is_a_violation(
    make_payload: Build, validate: Validate, column: str
) -> None:
    payload = make_payload("circuits")
    del payload[column]

    result = validate("circuits", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("circuits", make_payload("circuits", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD
