"""Loads the catalog of a published snapshot: its manifest and its real column types."""

import json
from collections import defaultdict

from vane_agent.adapters.duckdb_sandbox import open_sandbox_connection
from vane_agent.domain.catalog import Catalog
from vane_snapshots import SnapshotRef

_COLUMNS = (
    "SELECT table_name, column_name, data_type FROM information_schema.columns"
    " WHERE table_schema = 'main' ORDER BY table_name, ordinal_position"
)


def load_catalog(snapshot: SnapshotRef, gold_schema: str = "gold") -> Catalog:
    """Build the catalog of ``snapshot``.

    Tables, descriptions, grain and joins come from the manifest; column
    names and types come from the database, because dbt records types only
    when a contract is enforced.

    Args:
        snapshot: A resolved snapshot.
        gold_schema: The schema dbt built the Gold models in.

    Returns:
        The catalog of the snapshot.

    Raises:
        OSError: The manifest cannot be read.
        ValueError: The manifest is not a JSON object.
        duckdb.Error: The database cannot be opened.

    """
    manifest = _read_manifest(snapshot)
    return Catalog.from_manifest(manifest, gold_schema).with_column_types(_column_types(snapshot))


def _read_manifest(snapshot: SnapshotRef) -> dict[str, object]:
    try:
        manifest = json.loads(snapshot.manifest_path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"manifest of snapshot {snapshot.run_id} is not JSON: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"manifest of snapshot {snapshot.run_id} is not an object")
    return manifest


def _column_types(snapshot: SnapshotRef) -> dict[str, list[tuple[str, str]]]:
    connection = open_sandbox_connection(snapshot.database_path, memory_limit="256MB", threads=1)
    try:
        rows = connection.execute(_COLUMNS).fetchall()
    finally:
        connection.close()
    columns: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for table, column, sql_type in rows:
        columns[str(table)].append((str(column), str(sql_type)))
    return dict(columns)
