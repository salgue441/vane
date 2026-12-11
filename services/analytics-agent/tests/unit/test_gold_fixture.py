import json
from pathlib import Path

import duckdb

from vane_agent.testing import GOLD_RUN_ID, GOLD_TABLES, build_gold_snapshot, gold_manifest
from vane_snapshots import resolve_current


def test_the_snapshot_is_published_the_way_the_runner_publishes_it(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)

    assert resolve_current(tmp_path) == ref
    assert ref.run_id == GOLD_RUN_ID
    assert json.loads(ref.manifest_path.read_text()) == gold_manifest()


def test_every_manifest_model_is_a_table_with_rows_in_main(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)

    with duckdb.connect(str(ref.database_path), read_only=True) as connection:
        for name in GOLD_TABLES:
            row = connection.execute(f'SELECT count(*) FROM main."{name}"').fetchone()  # noqa: S608 - the names are the fixture's own constants
            assert row is not None
            assert row[0] > 0, name


def test_the_manifest_is_shaped_like_dbt_output() -> None:
    nodes = gold_manifest()["nodes"]

    drivers = nodes["model.vane.dim_drivers"]
    assert drivers["resource_type"] == "model"
    assert drivers["schema"] == "gold"
    assert drivers["meta"]["grain"]
    assert drivers["columns"]["id"]["description"]
    assert drivers["columns"]["id"]["data_type"] is None


def test_the_manifest_has_a_node_that_is_not_a_published_model() -> None:
    kinds = {node["resource_type"] for node in gold_manifest()["nodes"].values()}

    assert "test" in kinds


def test_a_second_run_id_can_be_published_alongside(tmp_path: Path) -> None:
    build_gold_snapshot(tmp_path)
    second = build_gold_snapshot(tmp_path, "20261211T120000000000Z-bbbbbb")

    assert resolve_current(tmp_path) == second
