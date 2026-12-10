from datetime import UTC, datetime
from uuid import UUID

from vane_contracts.domain.base import Contract
from vane_contracts.domain.registry import ContractRegistry
from vane_contracts.domain.result import Valid, Violation, ViolationReason


class Sample(Contract):
    count: int
    seen_at: datetime
    ref: UUID


def _registry() -> ContractRegistry:
    registry = ContractRegistry()
    registry.register("samples", 1, Sample)
    return registry


def test_json_strings_are_accepted_for_datetimes_and_uuids() -> None:
    payload = {
        "count": 12,
        "seen_at": "2026-12-10T10:00:00+00:00",
        "ref": "12345678-1234-5678-1234-567812345678",
    }

    result = _registry().validate("samples", payload)

    assert isinstance(result, Valid)
    assert result.record == Sample(
        count=12,
        seen_at=datetime(2026, 12, 10, 10, tzinfo=UTC),
        ref=UUID("12345678-1234-5678-1234-567812345678"),
    )


def test_string_is_rejected_where_an_int_is_required() -> None:
    payload = {
        "count": "12",
        "seen_at": "2026-12-10T10:00:00+00:00",
        "ref": "12345678-1234-5678-1234-567812345678",
    }

    result = _registry().validate("samples", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert "count" in result.detail
