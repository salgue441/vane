"""Encoding of Bronze batches as Parquet files."""

import io
from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq

from vane_consumer.adapters.arrow_schema import bronze_schema
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_contracts.domain.registry import ContractRegistry

_METADATA: dict[str, Callable[[BronzeRow], object]] = {
    "_op": lambda row: row.op.value,
    "_lsn": lambda row: row.lsn,
    "_source_ts_ms": lambda row: row.source_ts_ms,
    "_contract_version": lambda row: row.contract_version,
    "_ingested_at": lambda row: row.ingested_at,
}


class ParquetEncoder:
    """Turns a batch of validated rows into the bytes of one Parquet file."""

    def __init__(self, schemas: Mapping[str, pa.Schema]) -> None:
        """Create an encoder from the Bronze schema of each stream."""
        self._schemas = dict(schemas)

    @classmethod
    def from_registry(cls, registry: ContractRegistry) -> "ParquetEncoder":
        """Build the schemas from the latest contract of every stream."""
        return cls({s: bronze_schema(registry.model(s)) for s in registry.streams()})

    def encode(self, batch: BronzeBatch) -> bytes:
        """Return the Parquet bytes for a batch.

        Raises:
            KeyError: The batch's stream has no schema.

        """
        schema = self._schemas[batch.stream]
        table = pa.Table.from_pylist([_flatten(row) for row in batch.rows], schema=schema)
        sink = io.BytesIO()
        pq.write_table(table, sink)
        return sink.getvalue()


def _flatten(row: BronzeRow) -> dict[str, Any]:
    flat = {name: _plain(value) for name, value in row.values.items()}
    flat.update({name: read(row) for name, read in _METADATA.items()})
    return flat


def _plain(value: object) -> object:
    return str(value) if isinstance(value, UUID) else value
