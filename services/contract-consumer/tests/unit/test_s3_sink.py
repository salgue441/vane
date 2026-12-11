import io
from datetime import UTC, datetime
from typing import Any

import pyarrow.parquet as pq
import pytest
from vane_contracts.catalog import default_registry

from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.adapters.s3_sink import S3ParquetSink, bronze_key
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.envelope import Op
from vane_consumer.testing import circuit_row

WHEN = datetime(2026, 12, 10, 23, 59, 59, tzinfo=UTC)


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.fail = False

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> object:  # noqa: N803  (boto3 API)
        if self.fail:
            msg = "s3 down"
            raise ConnectionError(msg)
        self.objects[(Bucket, Key)] = Body
        return {}


def circuits_batch(offsets: list[int], partition: int = 0, created: datetime = WHEN) -> BronzeBatch:
    registry = default_registry()
    rows = []
    for offset in offsets:
        valid = registry.validate("circuits", circuit_row(offset))
        values: dict[str, Any] = valid.record.model_dump()  # type: ignore[union-attr]  # valid input
        rows.append(BronzeRow(offset, Op.CREATE, 1, 1, 1, created, values))
    return BronzeBatch("circuits", "vane.f1.circuits", partition, created, tuple(rows))


def test_the_key_is_table_date_offsets_and_partition() -> None:
    key = bronze_key(circuits_batch([10, 12, 15], partition=2))
    assert key == "circuits/dt=2026-12-10/10-15-p2.parquet"


def test_the_date_is_the_utc_date_of_the_batch() -> None:
    late = datetime(2026, 12, 10, 23, 30, tzinfo=UTC)
    early = datetime(2026, 12, 11, 0, 30, tzinfo=UTC)
    assert "dt=2026-12-10/" in bronze_key(circuits_batch([1], created=late))
    assert "dt=2026-12-11/" in bronze_key(circuits_batch([1], created=early))


def test_a_non_utc_creation_time_is_converted_before_dating() -> None:
    from datetime import timedelta, timezone

    plus_two = datetime(2026, 12, 11, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    assert "dt=2026-12-10/" in bronze_key(circuits_batch([1], created=plus_two))


def test_write_puts_the_encoded_file_under_the_key_and_returns_it() -> None:
    s3 = FakeS3()
    sink = S3ParquetSink(s3, "bronze", ParquetEncoder.from_registry(default_registry()))
    batch = circuits_batch([3, 4])
    key = sink.write(batch)
    assert key == "circuits/dt=2026-12-10/3-4-p0.parquet"
    table = pq.read_table(io.BytesIO(s3.objects[("bronze", key)]))
    assert table["id"].to_pylist() == [circuit_row(3)["id"], circuit_row(4)["id"]]


def test_writing_the_same_batch_twice_targets_the_same_object() -> None:
    s3 = FakeS3()
    sink = S3ParquetSink(s3, "bronze", ParquetEncoder.from_registry(default_registry()))
    sink.write(circuits_batch([3, 4]))
    sink.write(circuits_batch([3, 4]))
    assert len(s3.objects) == 1


def test_a_storage_error_propagates() -> None:
    s3 = FakeS3()
    s3.fail = True
    sink = S3ParquetSink(s3, "bronze", ParquetEncoder.from_registry(default_registry()))
    with pytest.raises(ConnectionError):
        sink.write(circuits_batch([1]))
