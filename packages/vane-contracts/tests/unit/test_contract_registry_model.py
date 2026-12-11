import pytest

from vane_contracts.catalog import default_registry
from vane_contracts.domain.base import Contract
from vane_contracts.domain.registry import ContractRegistry, UnknownStreamError
from vane_contracts.streams.circuits import CircuitV1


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


def test_model_defaults_to_the_latest_version(registry: ContractRegistry) -> None:
    assert registry.model("items") is ItemV2


def test_model_returns_the_requested_version(registry: ContractRegistry) -> None:
    assert registry.model("items", 1) is ItemV1


def test_model_of_unknown_stream_raises_domain_error(registry: ContractRegistry) -> None:
    with pytest.raises(UnknownStreamError, match="nope"):
        registry.model("nope")


def test_model_of_unknown_version_raises_domain_error(registry: ContractRegistry) -> None:
    with pytest.raises(UnknownStreamError, match=r"items.*9"):
        registry.model("items", 9)


def test_default_registry_exposes_the_circuit_model() -> None:
    assert default_registry().model("circuits") is CircuitV1
