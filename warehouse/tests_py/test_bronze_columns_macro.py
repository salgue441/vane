"""The Bronze column list in the dbt macro stays in step with the consumer's Arrow schema."""

import ast
import re

import pyarrow as pa
import pytest

from vane_consumer.adapters.arrow_schema import bronze_schema
from vane_contracts.catalog import default_registry
from warehouse.tests_py.paths import WAREHOUSE_DIR

DUCKDB_TYPES = {
    pa.string(): "varchar",
    pa.int64(): "bigint",
    pa.int32(): "integer",
    pa.bool_(): "boolean",
    pa.date32(): "date",
    pa.decimal128(7, 2): "decimal(7,2)",
    pa.timestamp("us", tz="UTC"): "timestamptz",
}


def _macro_columns() -> dict[str, list[tuple[str, str]]]:
    text = (WAREHOUSE_DIR / "macros" / "bronze_columns.sql").read_text()
    found: dict[str, list[tuple[str, str]]] = {}
    for table, body in re.findall(r"'(\w+)': (\[\[.*?\]\]),", text):
        found[table] = [tuple(pair) for pair in ast.literal_eval(body)]
    return found


def test_every_stream_is_listed_with_the_exact_columns_and_types() -> None:
    registry = default_registry()
    macro = _macro_columns()
    assert set(macro) == set(registry.streams())
    for stream in registry.streams():
        expected = [(f.name, DUCKDB_TYPES[f.type]) for f in bronze_schema(registry.model(stream))]
        assert macro[stream] == expected, stream


@pytest.mark.parametrize("stream", sorted(default_registry().streams()))
def test_every_stream_has_a_silver_model(stream: str) -> None:
    assert (WAREHOUSE_DIR / "models" / "silver" / f"stg_{stream}.sql").exists()
