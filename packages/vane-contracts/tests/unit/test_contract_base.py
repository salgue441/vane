import pytest
from pydantic import ValidationError

from vane_contracts.domain.base import Contract


class Sample(Contract):
    count: int


def test_contract_is_immutable() -> None:
    sample = Sample(count=1)

    with pytest.raises(ValidationError):
        sample.count = 2  # type: ignore[misc]


def test_contract_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        Sample.model_validate({"count": 1, "other": 2})


def test_contract_is_strict_about_types() -> None:
    with pytest.raises(ValidationError, match="count"):
        Sample.model_validate({"count": "1"})


def test_contract_errors_do_not_echo_input() -> None:
    with pytest.raises(ValidationError) as caught:
        Sample.model_validate({"count": "s3cret-value"})

    assert "s3cret-value" not in str(caught.value)
