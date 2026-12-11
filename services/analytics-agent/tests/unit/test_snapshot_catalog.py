import json
from pathlib import Path

import pytest
from vane_agent.adapters.snapshot_catalog import load_catalog

from vane_agent.domain.catalog import ColumnInfo
from vane_agent.testing import GOLD_TABLES, build_gold_snapshot


def test_the_catalog_has_the_manifest_tables_with_real_column_types(tmp_path: Path) -> None:
    catalog = load_catalog(build_gold_snapshot(tmp_path))

    assert sorted(catalog.tables) == sorted(GOLD_TABLES)
    assert catalog.table("dim_drivers").columns[0] == ColumnInfo(
        "id", "VARCHAR", "Driver identifier."
    )
    points = {c.name: c.type for c in catalog.table("mart_race_results").columns}["points"]
    assert points == "DECIMAL(5,2)"


def test_a_missing_manifest_is_an_os_error(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)
    ref.manifest_path.unlink()

    with pytest.raises(OSError, match="manifest"):
        load_catalog(ref)


def test_a_manifest_that_is_not_json_is_a_value_error(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)
    ref.manifest_path.write_text("{nope")

    with pytest.raises(ValueError, match="manifest"):
        load_catalog(ref)


def test_a_manifest_that_is_not_an_object_is_a_value_error(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)
    ref.manifest_path.write_text(json.dumps([1, 2]))

    with pytest.raises(ValueError, match="manifest"):
        load_catalog(ref)


def test_a_manifest_table_missing_from_the_database_keeps_its_documented_columns(
    tmp_path: Path,
) -> None:
    ref = build_gold_snapshot(tmp_path)
    manifest = json.loads(ref.manifest_path.read_text())
    manifest["nodes"]["model.vane.mart_extra"] = {
        **manifest["nodes"]["model.vane.dim_drivers"],
        "name": "mart_extra",
        "alias": "mart_extra",
    }
    ref.manifest_path.write_text(json.dumps(manifest))

    catalog = load_catalog(ref)

    assert catalog.table("mart_extra").columns[0] == ColumnInfo("id", "", "Driver identifier.")
