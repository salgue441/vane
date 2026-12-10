import pytest

from vane_contracts.domain.base import Contract
from vane_contracts.domain.registry import ContractRegistry, UnknownStreamError
from vane_contracts.domain.result import Valid, Violation, ViolationReason


class ItemV1(Contract):
    name: str


class ItemV2(Contract):
    name: str
    size: int


@pytest.fixture
def registry() -> ContractRegistry:
    registry = ContractRegistry()
    registry.register("items", 1, ItemV1)
    registry.register("items", 2, ItemV2)
    return registry


def test_latest_returns_highest_registered_version(registry: ContractRegistry) -> None:
    assert registry.latest("items") == 2


def test_latest_of_unknown_stream_raises_domain_error() -> None:
    with pytest.raises(UnknownStreamError, match="nope"):
        ContractRegistry().latest("nope")


def test_duplicate_registration_raises(registry: ContractRegistry) -> None:
    with pytest.raises(ValueError, match=r"items.*1"):
        registry.register("items", 1, ItemV1)


def test_validate_uses_latest_version_by_default(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "a", "size": 3})

    assert result == Valid("items", 2, ItemV2(name="a", size=3))


def test_validate_with_explicit_version(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "a"}, version=1)

    assert result == Valid("items", 1, ItemV1(name="a"))


def test_unknown_stream_is_a_violation(registry: ContractRegistry) -> None:
    payload = {"name": "a"}

    result = registry.validate("nope", payload)

    assert result == Violation("nope", None, ViolationReason.UNKNOWN_STREAM, "nope", payload)


def test_unknown_version_is_a_violation(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "a"}, version=9)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_VERSION
    assert result.version == 9


def test_unknown_field_is_a_violation(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "a", "extra": 1}, version=1)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD
    assert "extra" in result.detail


def test_missing_field_is_a_violation(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "a"})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD
    assert "size" in result.detail


def test_invalid_value_is_a_violation(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": 5}, version=1)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert "name" in result.detail


def test_unknown_field_outranks_missing_and_invalid(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"size": "x", "extra": 1})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD


def test_missing_field_outranks_invalid(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"size": "x"})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.MISSING_FIELD


def test_detail_names_every_offending_path_without_values(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": "top-secret", "size": "hunter2", "x": "y"})

    assert isinstance(result, Violation)
    assert "x" in result.detail
    assert "size" in result.detail
    assert "hunter2" not in result.detail
    assert "top-secret" not in result.detail


@pytest.mark.parametrize("payload", [None, 5, "text", [1, 2], [], True, 1.5])
def test_non_object_payload_is_a_violation(registry: ContractRegistry, payload: object) -> None:
    result = registry.validate("items", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE
    assert result.payload is payload


def test_unserialisable_payload_is_a_violation(registry: ContractRegistry) -> None:
    result = registry.validate("items", {"name": {1, 2}})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_self_referencing_payload_is_a_violation(registry: ContractRegistry) -> None:
    payload: dict[str, object] = {}
    payload["name"] = payload

    result = registry.validate("items", payload)

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_deeply_nested_payload_is_a_violation(registry: ContractRegistry) -> None:
    payload: object = "leaf"
    for _ in range(100_000):
        payload = [payload]

    result = registry.validate("items", {"name": payload})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.INVALID_VALUE


def test_streams_lists_every_registered_stream(registry: ContractRegistry) -> None:
    registry.register("other", 1, ItemV1)

    assert registry.streams() == frozenset({"items", "other"})


def test_streams_of_an_empty_registry_is_empty() -> None:
    assert ContractRegistry().streams() == frozenset()
