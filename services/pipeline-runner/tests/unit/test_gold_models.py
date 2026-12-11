from collections.abc import Mapping
from typing import Any

import pytest

from vane_runner.domain.gold import GoldModel, gold_models


def node(
    name: str,
    schema: str = "gold",
    *,
    resource_type: str = "model",
    materialized: str = "table",
    alias: str | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "alias": alias or name,
        "schema": schema,
        "resource_type": resource_type,
        "config": {"materialized": materialized},
    }


def manifest(*nodes: dict[str, Any]) -> Mapping[str, Any]:
    return {"nodes": {f"{n['resource_type']}.p.{n['name']}": n for n in nodes}}


def test_models_in_the_gold_schema_are_discovered_sorted() -> None:
    result = gold_models(manifest(node("mart_b"), node("dim_a"), node("stg_x", "silver")), "gold")

    assert result == [GoldModel("dim_a"), GoldModel("mart_b")]


def test_the_schema_is_configurable() -> None:
    result = gold_models(manifest(node("a", "analytics"), node("b")), "analytics")

    assert result == [GoldModel("a")]


def test_tests_seeds_and_snapshots_are_not_models() -> None:
    nodes = [
        node("t", resource_type="test"),
        node("s", resource_type="seed"),
        node("n", resource_type="snapshot"),
    ]

    assert gold_models(manifest(*nodes), "gold") == []


def test_ephemeral_models_have_no_relation_and_are_skipped() -> None:
    assert gold_models(manifest(node("e", materialized="ephemeral")), "gold") == []


def test_views_are_included() -> None:
    assert gold_models(manifest(node("v", materialized="view")), "gold") == [GoldModel("v")]


def test_the_relation_name_is_the_alias() -> None:
    assert gold_models(manifest(node("model_name", alias="relation")), "gold") == [
        GoldModel("relation")
    ]


def test_a_manifest_without_nodes_has_no_models() -> None:
    assert gold_models({}, "gold") == []


@pytest.mark.parametrize("name", ["bad name", 'x"y', "1abc", "a;b"])
def test_names_that_are_not_plain_identifiers_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="identifier"):
        gold_models(manifest(node(name)), "gold")
