import io
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid

from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.envelope import Op

INGESTED = datetime(2026, 12, 10, 23, 59, 1, 123456, tzinfo=UTC)
ENTRY = {
    "id": "00000000-0000-0000-0000-000000000001",
    "source_ref": "e-1",
    "created_at": "2026-01-01T00:00:00.000000Z",
    "updated_at": "2026-01-01T01:00:00.500000Z",
    "session_id": "00000000-0000-0000-0000-000000000002",
    "driver_id": "00000000-0000-0000-0000-000000000003",
    "team_id": "00000000-0000-0000-0000-000000000004",
    "car_number": 44,
    "grid": 0,
    "position": 1,
    "is_classified": True,
    "status": "finished",
    "points": "25.00",
    "time_ms": 5400123,
    "laps_completed": 57,
    "fastest_lap_rank": None,
    "is_final": True,
}


def make_row(payload: dict[str, Any], offset: int, op: Op = Op.CREATE) -> BronzeRow:
    result = default_registry().validate("session_entries", payload)
    assert isinstance(result, Valid)
    return BronzeRow(
        offset=offset,
        op=op,
        lsn=900 + offset,
        source_ts_ms=1_700_000_000_000 + offset,
        contract_version=result.version,
        ingested_at=INGESTED,
        values=result.record.model_dump(),
    )


@pytest.fixture
def encoder() -> ParquetEncoder:
    return ParquetEncoder.from_registry(default_registry())


def decode(data: bytes) -> pa.Table:
    return pq.read_table(io.BytesIO(data))


def batch_of(*rows: BronzeRow) -> BronzeBatch:
    return BronzeBatch("session_entries", "vane.f1.session_entries", 0, INGESTED, rows)


def test_the_file_carries_the_stream_schema(encoder: ParquetEncoder) -> None:
    table = decode(encoder.encode(batch_of(make_row(ENTRY, 5))))
    assert table.schema.field("points").type == pa.decimal128(7, 2)
    assert table.schema.field("created_at").type == pa.timestamp("us", tz="UTC")
    assert table.schema.field("_contract_version").type == pa.int32()


def test_contract_values_round_trip(encoder: ParquetEncoder) -> None:
    row = decode(encoder.encode(batch_of(make_row(ENTRY, 5)))).to_pylist()[0]
    assert row["id"] == "00000000-0000-0000-0000-000000000001"
    assert row["points"] == Decimal("25.00")
    assert row["status"] == "finished"
    assert row["fastest_lap_rank"] is None
    assert row["is_final"] is True
    assert row["created_at"] == datetime(2026, 1, 1, tzinfo=UTC)
    assert row["updated_at"] == datetime(2026, 1, 1, 1, 0, 0, 500000, tzinfo=UTC)


def test_metadata_columns_are_filled_from_the_row(encoder: ParquetEncoder) -> None:
    row = decode(encoder.encode(batch_of(make_row(ENTRY, 5, Op.UPDATE)))).to_pylist()[0]
    assert row["_op"] == "u"
    assert row["_lsn"] == 905
    assert row["_source_ts_ms"] == 1_700_000_000_005
    assert row["_contract_version"] == 1
    assert row["_ingested_at"] == INGESTED


def test_rows_keep_their_order(encoder: ParquetEncoder) -> None:
    table = decode(encoder.encode(batch_of(make_row(ENTRY, 5), make_row(ENTRY, 9, Op.DELETE))))
    assert table["_op"].to_pylist() == ["c", "d"]


def test_timestamps_with_an_offset_are_stored_in_utc(encoder: ParquetEncoder) -> None:
    payload = {**ENTRY, "created_at": "2026-01-01T02:00:00+02:00"}
    row = decode(encoder.encode(batch_of(make_row(payload, 1)))).to_pylist()[0]
    assert row["created_at"] == datetime(2026, 1, 1, tzinfo=UTC)


def test_dates_are_stored_as_dates(encoder: ParquetEncoder) -> None:
    driver = {
        "id": "00000000-0000-0000-0000-000000000013",
        "source_ref": "d",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "reference": "r",
        "forename": "A",
        "surname": "B",
        "abbreviation": None,
        "nationality": None,
        "permanent_number": None,
        "date_of_birth": "1985-03-14",
    }
    valid = default_registry().validate("drivers", driver)
    assert isinstance(valid, Valid)
    row = BronzeRow(1, Op.CREATE, 1, 1, 1, INGESTED, valid.record.model_dump())
    table = decode(encoder.encode(BronzeBatch("drivers", "vane.f1.drivers", 0, INGESTED, (row,))))
    assert table.to_pylist()[0]["date_of_birth"] == date(1985, 3, 14)
    assert UUID(table.to_pylist()[0]["id"]).int == 0x13
