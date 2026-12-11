"""Standings reconciliation, on the weekend fixture, with consistent and tampered references."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from warehouse.tests_py.bronze import Event, build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, query, run_dbt
from warehouse.tests_py.fixture_csv import entries_of, read_table
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration


def _weekend_points() -> dict[str, Decimal]:
    """Points per driver api_id over every race and sprint entry of the fixture."""
    api_ids = {r["id"]: r["api_id"] for r in read_table("driver")}
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for session_type in ("R", "SR"):
        for entry in entries_of(session_type):
            totals[api_ids[entry["driver"]]] += Decimal(entry["points"] or 0)
    return dict(totals)


def _team_points() -> dict[str, Decimal]:
    api_ids = {r["id"]: r["api_id"] for r in read_table("team")}
    team_drivers = {r["id"]: r["team_id"] for r in read_table("teamdriver")}
    round_entries = {r["id"]: r["team_driver_id"] for r in read_table("roundentry")}
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for session_type in ("R", "SR"):
        for entry in entries_of(session_type):
            team = api_ids[team_drivers[round_entries[entry["round_entry_id"]]]]
            totals[team] += Decimal(entry["points"] or 0)
    return dict(totals)


def _consistent_reference(events: list[Event]) -> list[Event]:
    """Rewrite reference rows so that they hold the weekend-only totals and ranks."""
    by_ref = {
        "reference_driver_standings": ("driver_id", "drivers", _weekend_points()),
        "reference_team_standings": ("team_id", "teams", _team_points()),
    }
    changed: list[Event] = []
    for table, (key, dim, totals) in by_ref.items():
        source_ref = {e.values["id"]: e.values["source_ref"] for e in events if e.table == dim}
        rows = [e for e in events if e.table == table]
        points = {e.values["id"]: totals.get(source_ref[e.values[key]], Decimal(0)) for e in rows}
        for event in rows:
            mine = points[event.values["id"]]
            rank = 1 + sum(1 for other in points.values() if other > mine)
            values: dict[str, Any] = {**event.values, "points": mine, "position": rank}
            changed.append(replace(event, op="u", lsn=event.lsn + 100_000, values=values))
    return changed


def _build(
    root: Path, extra: Callable[[list[Event]], list[Event]], variables: dict[str, Any]
) -> DbtRun:
    events = build_events(FIXTURE_DIR)
    write_bronze(root / "bronze", events)
    write_bronze(root / "bronze", extra(events), first_offset=50_000)
    return run_dbt(
        ["build"], bronze_root=root / "bronze", workdir=root / "run", extra_vars=variables
    )


def test_a_partial_season_is_skipped_by_default(fixture_build: DbtRun) -> None:
    assert fixture_build.success, fixture_build.failures()


def test_computed_points_never_exceed_the_season_to_date_reference(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select count(*) from gold.mart_driver_standings d "
        "join silver.stg_reference_driver_standings r "
        "on r.round_id = d.race_id and r.driver_id = d.driver_id where d.points > r.points",
    )
    assert rows[0][0] == 0


def test_weekend_only_standings_reconcile_with_a_consistent_reference(tmp_path: Path) -> None:
    run = _build(tmp_path, _consistent_reference, {"reconcile_incomplete_seasons": True})
    assert run.success, run.failures()
    rows = query(
        run.database,
        "select count(*), sum(points) from gold.mart_driver_standings where points > 0",
    )
    assert rows[0][0] > 0
    assert rows[0][1] == sum(_weekend_points().values())


def test_a_one_point_difference_fails_the_build(tmp_path: Path) -> None:
    def tampered(events: list[Event]) -> list[Event]:
        consistent = _consistent_reference(events)
        first = next(e for e in consistent if e.table == "reference_driver_standings")
        bumped = {**first.values, "points": first.values["points"] + 1}
        return [*consistent, replace(first, lsn=first.lsn + 1, values=bumped)]

    run = _build(tmp_path, tampered, {"reconcile_incomplete_seasons": True})
    assert not run.success
    assert any("reconcile_driver_standings" in f for f in run.failures())
