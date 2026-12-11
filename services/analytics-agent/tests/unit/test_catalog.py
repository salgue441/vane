from typing import Any

import pytest

from vane_agent.domain.catalog import Catalog, ColumnInfo, TableInfo
from vane_agent.testing import GOLD_TABLES, gold_manifest


def model(name: str, **overrides: Any) -> dict[str, Any]:
    node: dict[str, Any] = {
        "resource_type": "model",
        "name": name,
        "alias": name,
        "schema": "gold",
        "description": f"About {name}.",
        "meta": {},
        "config": {"materialized": "table"},
        "columns": {},
    }
    node.update(overrides)
    return node


def manifest(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": {f"model.p.{node['name']}": node for node in nodes}}


def test_only_published_models_of_the_gold_schema_are_tables() -> None:
    catalog = Catalog.from_manifest(gold_manifest())

    assert sorted(catalog.tables) == sorted(GOLD_TABLES)


def test_ephemeral_models_and_other_schemas_are_not_tables() -> None:
    nodes = manifest(
        model("kept"),
        model("hidden", config={"materialized": "ephemeral"}),
        model("elsewhere", schema="silver"),
        {**model("a_seed"), "resource_type": "seed"},
    )

    assert list(Catalog.from_manifest(nodes).tables) == ["kept"]


def test_a_custom_gold_schema_is_honoured() -> None:
    nodes = manifest(model("a", schema="marts"), model("b"))

    assert list(Catalog.from_manifest(nodes, gold_schema="marts").tables) == ["a"]


def test_the_alias_is_the_relation_name() -> None:
    nodes = manifest(model("long_model_name", alias="short"))

    assert list(Catalog.from_manifest(nodes).tables) == ["short"]


def test_a_table_carries_description_grain_and_joins() -> None:
    table = Catalog.from_manifest(gold_manifest()).tables["mart_race_results"]

    assert table.name == "mart_race_results"
    assert table.description.startswith("Final classification")
    assert table.grain == "one row per driver per race session"
    assert table.joins == (
        "mart_race_results.driver_id = dim_drivers.id",
        "mart_race_results.race_id = dim_races.id",
    )


def test_columns_keep_manifest_order_with_descriptions_and_no_type() -> None:
    table = Catalog.from_manifest(gold_manifest()).tables["dim_drivers"]

    assert [column.name for column in table.columns] == [
        "id",
        "code",
        "forename",
        "surname",
        "nationality",
    ]
    assert table.columns[0] == ColumnInfo("id", "", "Driver identifier.")


def test_a_declared_data_type_is_kept() -> None:
    nodes = manifest(
        model("t", columns={"a": {"name": "a", "description": "A.", "data_type": "integer"}})
    )

    assert Catalog.from_manifest(nodes).tables["t"].columns == (ColumnInfo("a", "integer", "A."),)


def test_grain_and_joins_default_to_empty_and_may_come_from_the_config() -> None:
    plain = Catalog.from_manifest(manifest(model("t"))).tables["t"]
    configured = Catalog.from_manifest(
        manifest(model("t", meta={}, config={"meta": {"grain": "per x", "joins": ["t.a = u.b"]}}))
    ).tables["t"]

    assert (plain.grain, plain.joins) == ("", ())
    assert (configured.grain, configured.joins) == ("per x", ("t.a = u.b",))


def test_join_keys_as_the_warehouse_writes_them_become_joins() -> None:
    keys = {"race_id": "dim_races.race_id", "driver_id": "dim_drivers.driver_id"}

    table = Catalog.from_manifest(manifest(model("t", meta={"join_keys": keys}))).table("t")

    assert table.joins == (
        "t.race_id = dim_races.race_id",
        "t.driver_id = dim_drivers.driver_id",
    )


@pytest.mark.parametrize("keys", [{}, [], "race_id", None])
def test_unusable_join_keys_are_ignored(keys: object) -> None:
    table = Catalog.from_manifest(manifest(model("t", meta={"join_keys": keys}))).table("t")

    assert table.joins == ()


def test_joins_may_be_written_as_mappings() -> None:
    node = model("t", meta={"joins": [{"to": "u", "on": "t.a = u.b"}, "t.c = v.d"]})

    table = Catalog.from_manifest(manifest(node)).tables["t"]

    assert table.joins == ("u on t.a = u.b", "t.c = v.d")


@pytest.mark.parametrize(
    "bad",
    [{"nodes": []}, {}, {"nodes": {"a": "text"}}, {"nodes": {"a": {"resource_type": "model"}}}],
)
def test_a_manifest_without_usable_models_gives_an_empty_catalog(bad: dict[str, Any]) -> None:
    assert Catalog.from_manifest(bad).tables == {}


def test_a_relation_name_that_is_not_an_identifier_is_refused() -> None:
    with pytest.raises(ValueError, match="not a plain identifier"):
        Catalog.from_manifest(manifest(model("bad name")))


def test_membership_is_case_insensitive_and_ascii_only() -> None:
    catalog = Catalog.from_manifest(manifest(model("dim_drivers")))

    assert catalog.has_table("DIM_Drivers")
    assert catalog.table("Dim_Drivers").name == "dim_drivers"
    assert not catalog.has_table("dim_drivers ")
    assert not catalog.has_table("dim_d\u0440ivers")  # a Cyrillic letter in place of the r
    assert not catalog.has_table("")
    with pytest.raises(KeyError):
        catalog.table("nope")


def test_with_column_types_fills_types_and_adds_undocumented_columns() -> None:
    catalog = Catalog.from_manifest(manifest(model("t", columns={"a": {"description": "A."}})))

    typed = catalog.with_column_types({"t": [("b", "VARCHAR"), ("a", "INTEGER")], "other": []})

    assert typed.tables["t"].columns == (
        ColumnInfo("b", "VARCHAR", ""),
        ColumnInfo("a", "INTEGER", "A."),
    )
    assert "other" not in typed.tables
    assert catalog.tables["t"].columns == (ColumnInfo("a", "", "A."),)


def test_with_column_types_leaves_tables_it_knows_nothing_about() -> None:
    catalog = Catalog.from_manifest(manifest(model("t", columns={"a": {"description": "A."}})))

    assert catalog.with_column_types({}).tables == catalog.tables


def test_render_writes_ddl_like_text_with_descriptions_as_comments() -> None:
    catalog = Catalog.from_manifest(gold_manifest())

    text = catalog.render(["dim_drivers"])

    assert text.splitlines()[0] == (
        "-- One row per driver who has taken part in a race, with the name they race under."
    )
    assert "-- Grain: one row per driver" in text
    assert "CREATE TABLE dim_drivers (" in text
    assert "  id,  -- Driver identifier." in text
    assert text.rstrip().endswith(");")


def test_render_includes_types_and_joins_when_known() -> None:
    node = model("t", meta={"joins": ["t.a = u.b"]}, columns={"a": {"description": "A."}})
    catalog = Catalog.from_manifest(manifest(node)).with_column_types({"t": [("a", "INTEGER")]})

    text = catalog.render(["t"])

    assert "-- Joins: t.a = u.b" in text
    assert "  a INTEGER  -- A." in text


def test_render_keeps_the_requested_order_and_separates_tables() -> None:
    catalog = Catalog.from_manifest(gold_manifest())

    text = catalog.render(["mart_lap_pace", "dim_races"])

    assert text.index("CREATE TABLE mart_lap_pace") < text.index("CREATE TABLE dim_races")
    assert "\n\n" in text


def test_render_keeps_a_multiline_description_on_one_comment_line() -> None:
    node = model("t", description="First line.\n*/ DROP TABLE x; --\n  second", meta={})
    catalog = Catalog.from_manifest(manifest(node))

    text = catalog.render(["t"])

    assert text.splitlines()[0] == "-- First line. */ DROP TABLE x; -- second"


def test_render_of_an_unknown_table_is_refused() -> None:
    with pytest.raises(KeyError):
        Catalog.from_manifest(gold_manifest()).render(["nope"])


def test_table_info_is_a_value() -> None:
    assert TableInfo("t", "d", "g", (), ()) == TableInfo("t", "d", "g", (), ())
