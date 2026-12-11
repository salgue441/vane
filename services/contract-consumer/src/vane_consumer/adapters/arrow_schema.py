"""Arrow schemas for Bronze tables, derived from the contract models."""

import pyarrow as pa
from pydantic import BaseModel

from vane_consumer.domain.fields import FieldKind, field_specs

_UTC_MICROS = pa.timestamp("us", tz="UTC")

_ARROW_TYPES: dict[FieldKind, pa.DataType] = {
    FieldKind.UUID: pa.string(),
    FieldKind.DATETIME: _UTC_MICROS,
    FieldKind.DATE: pa.date32(),
    FieldKind.DECIMAL: pa.decimal128(7, 2),
    FieldKind.STRING: pa.string(),
    FieldKind.BOOL: pa.bool_(),
    FieldKind.INT: pa.int64(),
}

_METADATA = (
    pa.field("_op", pa.string(), nullable=False),
    pa.field("_lsn", pa.int64(), nullable=False),
    pa.field("_source_ts_ms", pa.int64(), nullable=False),
    pa.field("_contract_version", pa.int32(), nullable=False),
    pa.field("_ingested_at", _UTC_MICROS, nullable=False),
)


def arrow_type(kind: FieldKind) -> pa.DataType:
    """Return the Arrow type that stores values of a field kind."""
    return _ARROW_TYPES[kind]


def bronze_schema(model: type[BaseModel]) -> pa.Schema:
    """Build the Bronze schema for a contract: its fields, then the metadata columns."""
    fields = [
        pa.field(name, arrow_type(spec.kind), nullable=spec.nullable)
        for name, spec in field_specs(model).items()
    ]
    return pa.schema([*fields, *_METADATA])
