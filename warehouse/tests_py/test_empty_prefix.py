"""Review Focus 3: a Bronze prefix with no files must not break the build."""

import shutil
from pathlib import Path

import pytest

from warehouse.tests_py.bronze import build_events, write_bronze
from warehouse.tests_py.dbt_harness import query, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR
from warehouse.tests_py.test_silver import TABLES

GOLD_MODELS = [
    "dim_circuits",
    "dim_drivers",
    "dim_races",
    "dim_teams",
    "mart_driver_standings",
    "mart_lap_pace",
    "mart_pit_stops",
    "mart_qualifying",
    "mart_race_results",
    "mart_team_standings",
]


def _table_exists(database: Path, schema: str, name: str) -> bool:
    rows = query(
        database,
        f"select count(*) from information_schema.tables "  # noqa: S608  (fixed names)
        f"where table_schema = '{schema}' and table_name = '{name}'",
    )
    return bool(rows[0][0])


def test_some_tables_with_files_and_some_without(tmp_path: Path) -> None:
    bronze = tmp_path / "bronze"
    write_bronze(bronze, build_events(FIXTURE_DIR))
    for table in ("laps", "pit_stops", "reference_team_standings"):
        shutil.rmtree(bronze / table)
    run = run_dbt(["build"], bronze_root=bronze, workdir=tmp_path / "run")
    assert run.success, run.failures()
    counts = {
        t: query(run.database, f"select count(*) from silver.stg_{t}")[0][0]  # noqa: S608
        for t in TABLES
    }
    assert counts["laps"] == counts["pit_stops"] == counts["reference_team_standings"] == 0
    assert counts["session_entries"] > 0
    lap_pace = query(run.database, "select count(*) from gold.mart_lap_pace")
    assert lap_pace[0][0] == 0
    results = query(run.database, "select count(*) from gold.mart_race_results")
    assert results[0][0] > 0


@pytest.mark.parametrize("bronze_exists", [True, False])
def test_no_table_has_files(tmp_path: Path, *, bronze_exists: bool) -> None:
    bronze = tmp_path / "bronze"
    if bronze_exists:
        bronze.mkdir()
    run = run_dbt(["build"], bronze_root=bronze, workdir=tmp_path / "run")
    assert run.success, run.failures()
    for table in TABLES:
        assert _table_exists(run.database, "silver", f"stg_{table}")
    for model in GOLD_MODELS:
        assert _table_exists(run.database, "gold", model)
        rows = query(run.database, f"select count(*) from gold.{model}")  # noqa: S608
        assert rows[0][0] == 0
