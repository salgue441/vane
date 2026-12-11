"""Silver models: latest row per id, typed, with soft deletes."""

import pytest

from warehouse.tests_py.dbt_harness import DbtRun, query

pytestmark = pytest.mark.integration

TABLES = [
    "circuits",
    "drivers",
    "teams",
    "seasons",
    "rounds",
    "sessions",
    "session_entries",
    "laps",
    "pit_stops",
    "reference_driver_standings",
    "reference_team_standings",
]
OPTIONAL_TABLES = [
    "stints",
    "race_control_messages",
    "weather_samples",
    "telemetry_car",
    "telemetry_position",
]


@pytest.mark.parametrize("table", TABLES)
def test_every_silver_model_is_built_in_schema_silver(fixture_build: DbtRun, table: str) -> None:
    rows = query(fixture_build.database, f"select count(*) from silver.stg_{table}")
    assert rows[0][0] > 0


def test_ids_are_typed_as_uuid(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select data_type from information_schema.columns "
        "where table_schema = 'silver' and table_name = 'stg_session_entries' "
        "and column_name in ('id', 'session_id', 'driver_id', 'team_id')",
    )
    assert {r[0] for r in rows} == {"UUID"}
