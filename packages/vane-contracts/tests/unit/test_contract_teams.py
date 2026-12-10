from collections.abc import Callable

from vane_contracts.domain.result import Valid, Violation, ViolationReason
from vane_contracts.streams.teams import TeamV1

type Payload = dict[str, object]
type Build = Callable[..., Payload]
type Validate = Callable[[str, Payload], Valid | Violation]


def test_valid_team_passes(make_payload: Build, validate: Validate) -> None:
    result = validate("teams", make_payload("teams"))

    assert isinstance(result, Valid)
    assert isinstance(result.record, TeamV1)


def test_nullable_nationality_accepts_null(make_payload: Build, validate: Validate) -> None:
    assert isinstance(validate("teams", make_payload("teams", nationality=None)), Valid)


def test_missing_nullable_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    payload = make_payload("teams")
    del payload["nationality"]

    result = validate("teams", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_unknown_column_is_a_violation(make_payload: Build, validate: Validate) -> None:
    result = validate("teams", make_payload("teams", surprise=1))

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD
