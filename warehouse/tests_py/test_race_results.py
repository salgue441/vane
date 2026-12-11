"""mart_race_results against the committed weekend fixture."""

from decimal import Decimal

import pytest

from warehouse.tests_py.dbt_harness import DbtRun, query
from warehouse.tests_py.fixture_csv import driver_names, entries_of

pytestmark = pytest.mark.integration

FINISHED_STATUSES = {"0", "1"}


def _expected_top(session_type: str, count: int) -> list[str]:
    names = driver_names()
    ranked = sorted(entries_of(session_type), key=lambda e: int(e["position"]))
    return [names[e["driver"]] for e in ranked[:count]]


def test_winner_and_podium_of_the_race_match_the_fixture(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select driver_name from gold.mart_race_results "
        "where session_type = 'R' and is_podium order by finish_position",
    )
    assert [r[0] for r in rows] == _expected_top("R", 3)
    winners = query(
        fixture_build.database,
        "select driver_name from gold.mart_race_results where is_win",
    )
    assert [r[0] for r in winners] == _expected_top("R", 1)


def test_the_sprint_has_no_win_or_podium(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select count(*) filter (where is_win or is_podium), count(*) "
        "from gold.mart_race_results where is_sprint",
    )
    assert rows[0][0] == 0
    assert rows[0][1] == len(entries_of("SR"))


def test_one_row_per_race_and_sprint_entry(fixture_build: DbtRun) -> None:
    rows = query(fixture_build.database, "select count(*) from gold.mart_race_results")
    assert rows[0][0] == len(entries_of("R")) + len(entries_of("SR"))


def test_points_and_winner_points(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select points from gold.mart_race_results where is_win",
    )
    expected = [Decimal(e["points"]) for e in entries_of("R") if e["position"] == "1"]
    assert [r[0] for r in rows] == expected


def test_dnf_follows_the_result_status(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select count(*) filter (where is_dnf) from gold.mart_race_results "
        "where session_type = 'R'",
    )
    expected = sum(1 for e in entries_of("R") if e["status"] not in FINISHED_STATUSES)
    assert rows[0][0] == expected


def test_positions_gained_is_grid_minus_finish(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select count(*) from gold.mart_race_results "
        "where grid_position > 0 "
        "and positions_gained is distinct from grid_position - finish_position",
    )
    assert rows[0][0] == 0
