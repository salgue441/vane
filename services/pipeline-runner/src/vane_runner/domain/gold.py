"""Gold models, discovered from the dbt manifest rather than listed by hand."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True, slots=True, order=True)
class GoldModel:
    """A dbt model that is published.

    Attributes:
        name: The relation name inside the Gold schema, which is the model's
            alias when it has one.

    """

    name: str


def gold_models(manifest: Mapping[str, Any], schema: str) -> list[GoldModel]:
    """List the models a dbt manifest places in ``schema``.

    Ephemeral models have no relation and are skipped. Tests, seeds and
    snapshots are not models.

    Args:
        manifest: The parsed dbt ``manifest.json``.
        schema: The Gold schema name.

    Returns:
        The models sorted by name.

    Raises:
        ValueError: A relation name is not a plain SQL identifier, so it
            could not be quoted safely.

    """
    found = [
        _relation_name(node)
        for node in manifest.get("nodes", {}).values()
        if _is_published_model(node, schema)
    ]
    return [GoldModel(name) for name in sorted(found)]


def _is_published_model(node: Mapping[str, Any], schema: str) -> bool:
    return (
        node.get("resource_type") == "model"
        and node.get("schema") == schema
        and node.get("config", {}).get("materialized") != "ephemeral"
    )


def _relation_name(node: Mapping[str, Any]) -> str:
    name = str(node.get("alias") or node["name"])
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"model relation {name!r} is not a plain identifier")
    return name
