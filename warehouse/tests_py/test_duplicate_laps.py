"""A repeated lap number that reaches Bronze is dropped in Silver, not published or fatal.

The consumer quarantines these, but it forgets what it has seen when it
restarts. Bronze is append-only, so a build that merely failed on such a row
would fail for good.
"""

from dataclasses import replace
from pathlib import Path
from uuid import UUID

import duckdb
import pytest

from warehouse.tests_py.bronze import Event, build_events, write_bronze
from warehouse.tests_py.dbt_harness import release_database, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration

GHOST_ID = UUID("00000000-0000-0000-0000-00000000dead")


def _ghost_of(lap: Event, lsn: int) -> Event:
    values = {**lap.values, "id": GHOST_ID, "source_ref": "ghost", "lap_time_ms": 1}
    return replace(lap, lsn=lsn, values=values)


def test_the_lap_that_claimed_the_number_first_wins(tmp_path: Path) -> None:
    events = build_events(FIXTURE_DIR)
    lap = next(e for e in events if e.table == "laps")
    # The real lap is updated after the intruder arrived: its first appearance
    # still decides, not its latest.
    updated = replace(lap, op="u", lsn=200_000)
    write_bronze(tmp_path / "bronze", events)
    write_bronze(tmp_path / "bronze", [_ghost_of(lap, 100_000), updated], first_offset=50_000)

    run = run_dbt(["build"], bronze_root=tmp_path / "bronze", workdir=tmp_path / "run")

    assert run.success, run.failures()
    release_database()
    with duckdb.connect(str(run.database), read_only=True) as connection:
        found = connection.execute(
            "select cast(id as varchar) from silver.stg_laps "
            "where session_entry_id = cast(? as uuid) and lap_number = ?",
            [str(lap.values["session_entry_id"]), lap.values["lap_number"]],
        ).fetchall()
    assert found == [(str(lap.values["id"]),)]


def test_the_dropped_lap_is_reported_as_a_warning(tmp_path: Path) -> None:
    events = build_events(FIXTURE_DIR)
    lap = next(e for e in events if e.table == "laps")
    write_bronze(tmp_path / "bronze", events)
    write_bronze(tmp_path / "bronze", [_ghost_of(lap, 100_000)], first_offset=50_000)

    run = run_dbt(["build"], bronze_root=tmp_path / "bronze", workdir=tmp_path / "run")

    assert run.success, run.failures()
    nodes = getattr(run.result.result, "results", [])
    warned = {node.node.name for node in nodes if str(node.status) == "warn"}
    assert "duplicate_lap_numbers_in_bronze" in warned
