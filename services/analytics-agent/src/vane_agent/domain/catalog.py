"""What the agent knows about the warehouse: the Gold models in a dbt manifest.

Nothing about the warehouse is hard-coded. Table and column names,
descriptions, grain and joins all come from the ``manifest-<run_id>.json`` that
the runner publishes next to each snapshot.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from vane_agent.domain.names import fold

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class ColumnInfo:
    """One column of a Gold table.

    Attributes:
        name: Column name.
        type: DuckDB type name; empty when unknown.
        description: What the column holds, from the dbt documentation.

    """

    name: str
    type: str
    description: str


@dataclass(frozen=True, slots=True)
class TableInfo:
    """One Gold table.

    Attributes:
        name: Relation name in the snapshot.
        description: What the table is for.
        grain: What one row stands for, from ``meta.grain``; may be empty.
        joins: Ways to join it to other tables, from ``meta.join_keys`` or
            ``meta.joins``.
        columns: Columns in documentation order.

    """

    name: str
    description: str
    grain: str
    joins: tuple[str, ...]
    columns: tuple[ColumnInfo, ...]


@dataclass(frozen=True, slots=True)
class Catalog:
    """The tables a query may read.

    Attributes:
        tables: Tables by lower-case relation name.

    """

    tables: Mapping[str, TableInfo]

    @classmethod
    def from_manifest(cls, manifest: Mapping[str, Any], gold_schema: str = "gold") -> "Catalog":
        """Build the catalog from a parsed dbt ``manifest.json``.

        Only models in ``gold_schema`` that have a relation (not ephemeral
        ones) are tables. Anything else in the manifest is ignored.

        Args:
            manifest: The parsed manifest.
            gold_schema: The schema dbt builds the Gold models in.

        Returns:
            The catalog; empty when the manifest has no usable models.

        Raises:
            ValueError: A relation name is not a plain SQL identifier.

        """
        nodes = manifest.get("nodes")
        if not isinstance(nodes, Mapping):
            return cls({})
        tables = [
            _table(node)
            for node in nodes.values()
            if isinstance(node, Mapping) and _is_published_model(node, gold_schema)
        ]
        return cls({fold(table.name): table for table in sorted(tables, key=_by_name)})

    def has_table(self, name: str) -> bool:
        """Whether ``name`` is a catalog table, ignoring ASCII case."""
        return _key(name) in self.tables

    def table(self, name: str) -> TableInfo:
        """Return the table called ``name``, ignoring ASCII case.

        Raises:
            KeyError: There is no such table.

        """
        return self.tables[_key(name)]

    def with_column_types(self, types: Mapping[str, Sequence[tuple[str, str]]]) -> "Catalog":
        """Return a catalog whose columns follow the database's own list.

        dbt records a column type only when a contract is enforced, so the
        types and the undocumented columns come from the snapshot database.
        Documentation of a column is kept; tables the database does not
        describe are left as they are, and tables only the database knows are
        not added.

        Args:
            types: ``(column, type)`` pairs in table order, by table name.

        Returns:
            A new catalog.

        """
        return Catalog(
            {
                key: _typed(table, types[table.name]) if table.name in types else table
                for key, table in self.tables.items()
            }
        )

    def render(self, tables: Iterable[str]) -> str:
        """Describe tables as compact DDL-like text for a prompt.

        Args:
            tables: Table names, in the order they should appear.

        Returns:
            One ``CREATE TABLE`` block per table, descriptions as comments.

        Raises:
            KeyError: A name is not a catalog table.

        """
        return "\n\n".join(_render_table(self.table(name)) for name in tables)


def _by_name(table: TableInfo) -> str:
    return table.name


def _key(name: str) -> str:
    return fold(name)


def _is_published_model(node: Mapping[str, Any], gold_schema: str) -> bool:
    config = node.get("config")
    materialized = config.get("materialized") if isinstance(config, Mapping) else None
    return (
        node.get("resource_type") == "model"
        and node.get("schema") == gold_schema
        and materialized != "ephemeral"
        and bool(node.get("alias") or node.get("name"))
    )


def _table(node: Mapping[str, Any]) -> TableInfo:
    name = str(node.get("alias") or node["name"])
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"model relation {name!r} is not a plain identifier")
    meta = _meta(node)
    return TableInfo(
        name,
        str(node.get("description") or ""),
        str(meta.get("grain") or ""),
        (*(_join_text(entry) for entry in meta.get("joins") or ()), *_key_joins(name, meta)),
        _columns(node.get("columns")),
    )


def _meta(node: Mapping[str, Any]) -> Mapping[str, Any]:
    meta = node.get("meta")
    if isinstance(meta, Mapping) and meta:
        return meta
    config = node.get("config")
    config_meta = config.get("meta") if isinstance(config, Mapping) else None
    return config_meta if isinstance(config_meta, Mapping) else {}


def _join_text(entry: object) -> str:
    if isinstance(entry, Mapping):
        return f"{entry.get('to', '')} on {entry.get('on', '')}"
    return str(entry)


def _key_joins(name: str, meta: Mapping[str, Any]) -> tuple[str, ...]:
    """Spell out ``meta.join_keys``, a map of column to ``table.column``."""
    keys = meta.get("join_keys")
    if not isinstance(keys, Mapping):
        return ()
    return tuple(f"{name}.{column} = {target}" for column, target in keys.items())


def _columns(raw: object) -> tuple[ColumnInfo, ...]:
    if not isinstance(raw, Mapping):
        return ()
    return tuple(
        ColumnInfo(
            str(name),
            str(column.get("data_type") or ""),
            str(column.get("description") or ""),
        )
        for name, column in raw.items()
        if isinstance(column, Mapping)
    )


def _typed(table: TableInfo, actual: Sequence[tuple[str, str]]) -> TableInfo:
    documented = {fold(column.name): column for column in table.columns}
    columns = tuple(
        ColumnInfo(name, sql_type, documented[fold(name)].description)
        if fold(name) in documented
        else ColumnInfo(name, sql_type, "")
        for name, sql_type in actual
    )
    return replace(table, columns=columns)


def _one_line(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _render_table(table: TableInfo) -> str:
    header = [f"-- {_one_line(table.description)}"] if table.description else []
    if table.grain:
        header.append(f"-- Grain: {_one_line(table.grain)}")
    if table.joins:
        header.append("-- Joins: " + "; ".join(_one_line(join) for join in table.joins))
    last = len(table.columns) - 1
    body = [
        _render_column(column, final=index == last) for index, column in enumerate(table.columns)
    ]
    return "\n".join([*header, f"CREATE TABLE {table.name} (", *body, ");"])


def _render_column(column: ColumnInfo, *, final: bool) -> str:
    declaration = f"{column.name} {column.type}".rstrip()
    comment = f"  -- {_one_line(column.description)}" if column.description else ""
    return f"  {declaration}{'' if final else ','}{comment}"
