"""The Bronze generator writes files the consumer's own schema describes."""

from pathlib import Path

import pyarrow.parquet as pq

from vane_consumer.adapters.arrow_schema import bronze_schema
from vane_contracts.catalog import default_registry
from warehouse.tests_py.bronze import build_events, write_bronze
from warehouse.tests_py.paths import FIXTURE_DIR

EXPECTED_ROWS = {
    "circuits": 1,
    "drivers": 21,
    "teams": 10,
    "seasons": 1,
    "rounds": 1,
    "sessions": 9,
    "session_entries": 130,
    "laps": 1886,
    "pit_stops": 41,
    "reference_driver_standings": 21,
    "reference_team_standings": 10,
}


def test_every_table_lands_with_the_consumer_schema(tmp_path: Path) -> None:
    write_bronze(tmp_path, build_events(FIXTURE_DIR))
    registry = default_registry()
    for table, expected in EXPECTED_ROWS.items():
        files = sorted(tmp_path.glob(f"{table}/dt=*/*.parquet"))
        assert files, table
        tables = [pq.read_table(f) for f in files]
        assert sum(t.num_rows for t in tables) == expected, table
        assert all(t.schema.equals(bronze_schema(registry.model(table))) for t in tables), table


def test_files_follow_the_consumer_key_layout(tmp_path: Path) -> None:
    write_bronze(tmp_path, build_events(FIXTURE_DIR))
    names = [p.name for p in tmp_path.glob("laps/dt=*/*.parquet")]
    assert all(n.endswith("-p0.parquet") and "-" in n for n in names)
