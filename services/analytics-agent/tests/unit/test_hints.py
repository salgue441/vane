import pytest

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.hints import column_hint


@pytest.mark.parametrize(
    "message",
    [
        'Binder Error: Referenced column "lap_time_ms" not found in FROM clause!',
        'Binder Error: Table "r" does not have a column named "lap_time_ms"',
        'Binder Error: Referenced column "LAP_TIME_MS" not found in FROM clause!',
    ],
)
def test_a_missing_column_is_traced_to_the_tables_that_have_it(
    message: str, catalog: Catalog
) -> None:
    assert column_hint(message, catalog).endswith("is a column of: mart_lap_pace.")


def test_every_table_with_the_column_is_named(catalog: Catalog) -> None:
    hint = column_hint('Referenced column "driver_id" not found', catalog)

    assert "mart_driver_standings, mart_lap_pace, mart_race_results" in hint


@pytest.mark.parametrize(
    "message",
    ['Referenced column "no_such_thing" not found', "Binder Error: something else", ""],
)
def test_otherwise_there_is_nothing_to_add(message: str, catalog: Catalog) -> None:
    assert column_hint(message, catalog) == ""


def test_a_table_asked_for_a_column_it_lacks_has_its_columns_listed(catalog: Catalog) -> None:
    hint = column_hint('Table "dim_drivers" does not have a column named "lap_time_ms"', catalog)

    assert "The columns of dim_drivers are: " in hint
    assert "surname" in hint
    assert "is a column of: mart_lap_pace." in hint


def test_an_alias_is_not_mistaken_for_a_table(catalog: Catalog) -> None:
    hint = column_hint('Table "d" does not have a column named "lap_time_ms"', catalog)

    assert "The columns of" not in hint
