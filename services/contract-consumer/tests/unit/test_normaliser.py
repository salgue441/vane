from datetime import date

import pytest

from vane_consumer.domain.normaliser import Normaliser
from vane_contracts.catalog import default_registry
from vane_contracts.domain.base import Contract
from vane_contracts.domain.registry import ContractRegistry


class Dated(Contract):
    name: str
    born: date | None
    died: date


@pytest.fixture
def normaliser() -> Normaliser:
    registry = ContractRegistry()
    registry.register("dated", 1, Dated)
    return Normaliser.from_registry(registry)


def test_epoch_days_become_iso_dates(normaliser: Normaliser) -> None:
    row = normaliser.normalise("dated", {"name": "x", "born": 5551, "died": 0})
    assert row == {"name": "x", "born": "1985-03-14", "died": "1970-01-01"}


def test_negative_epoch_days_precede_1970(normaliser: Normaliser) -> None:
    row = normaliser.normalise("dated", {"born": -1, "died": -365})
    assert row == {"born": "1969-12-31", "died": "1969-01-01"}


def test_null_dates_stay_null(normaliser: Normaliser) -> None:
    assert normaliser.normalise("dated", {"born": None})["born"] is None


@pytest.mark.parametrize("value", ["1985-03-14", True, 1.5, [1]])
def test_values_that_are_not_epoch_days_are_left_for_the_contract(
    normaliser: Normaliser, value: object
) -> None:
    assert normaliser.normalise("dated", {"born": value})["born"] == value


def test_an_out_of_range_day_count_is_left_for_the_contract(normaliser: Normaliser) -> None:
    assert normaliser.normalise("dated", {"born": 10**12})["born"] == 10**12


def test_the_input_is_not_mutated(normaliser: Normaliser) -> None:
    original = {"born": 5551}
    normaliser.normalise("dated", original)
    assert original == {"born": 5551}


def test_fields_outside_the_contract_pass_through(normaliser: Normaliser) -> None:
    assert normaliser.normalise("dated", {"extra": 5551})["extra"] == 5551


def test_an_unknown_stream_passes_through(normaliser: Normaliser) -> None:
    assert normaliser.normalise("other", {"born": 5551}) == {"born": 5551}


def test_date_fields_come_from_the_contracts_not_from_the_normaliser() -> None:
    normaliser = Normaliser.from_registry(default_registry())
    assert normaliser.date_fields("drivers") == frozenset({"date_of_birth"})
    assert normaliser.date_fields("rounds") == frozenset({"race_date"})
    assert normaliser.date_fields("circuits") == frozenset()
