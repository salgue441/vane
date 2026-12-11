import io
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from mypy_boto3_s3 import S3Client

from vane_runner.adapters.s3_dlq import Boto3ObjectReader, S3DlqCounter

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


def parquet(reasons: list[str | None], *, column: str = "reason") -> bytes:
    sink = io.BytesIO()
    pq.write_table(pa.table({column: reasons, "detail": ["d"] * len(reasons)}), sink)
    return sink.getvalue()


class MemoryObjects:
    def __init__(self, objects: Mapping[str, bytes]) -> None:
        self._objects = objects

    def list_keys(self, prefix: str) -> Iterator[str]:
        yield from sorted(key for key in self._objects if key.startswith(prefix))

    def read(self, key: str) -> bytes:
        return self._objects[key]


def test_rows_are_counted_by_reason_across_files() -> None:
    store = MemoryObjects(
        {
            "dlq/dt=2026-12-10/0-5.parquet": parquet(["bad_json", "bad_json", "unknown_stream"]),
            "dlq/dt=2026-12-11/6-9.parquet": parquet(["bad_json", "contract_violation"]),
        }
    )

    assert S3DlqCounter(store).counts() == {
        "bad_json": 3,
        "unknown_stream": 1,
        "contract_violation": 1,
    }


def test_an_empty_prefix_counts_nothing() -> None:
    assert S3DlqCounter(MemoryObjects({"circuits/dt=x/1-1.parquet": b"x"})).counts() == {}


def test_only_the_dlq_prefix_is_read() -> None:
    store = MemoryObjects({"dlq/dt=a/1.parquet": parquet(["r"]), "laps/dt=a/1.parquet": b"nope"})

    assert S3DlqCounter(store).counts() == {"r": 1}


def test_objects_that_are_not_parquet_are_skipped() -> None:
    store = MemoryObjects(
        {"dlq/": b"", "dlq/dt=a/_SUCCESS": b"", "dlq/dt=a/1.parquet": parquet(["r"])}
    )

    assert S3DlqCounter(store).counts() == {"r": 1}


def test_a_missing_reason_counts_as_unknown() -> None:
    store = MemoryObjects({"dlq/dt=a/1.parquet": parquet([None, "r"])})

    assert S3DlqCounter(store).counts() == {"unknown": 1, "r": 1}


def test_a_file_without_a_reason_column_is_an_error() -> None:
    store = MemoryObjects({"dlq/dt=a/1.parquet": parquet(["r"], column="other")})

    with pytest.raises(ValueError, match="reason"):
        S3DlqCounter(store).counts()


def test_the_prefix_is_configurable() -> None:
    store = MemoryObjects({"quarantine/1.parquet": parquet(["r"]), "dlq/1.parquet": parquet(["x"])})

    assert S3DlqCounter(store, prefix="quarantine/").counts() == {"r": 1}


class FakePaginator:
    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self._calls = calls

    def paginate(self, **kwargs: Any) -> Iterator[dict[str, Any]]:
        self._calls.append(kwargs)
        yield {"Contents": [{"Key": "dlq/a.parquet"}]}
        yield {}
        yield {"Contents": [{"Key": "dlq/b.parquet"}]}


class FakeS3:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def get_paginator(self, name: str) -> FakePaginator:
        assert name == "list_objects_v2"
        return FakePaginator(self.calls)

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"Body": io.BytesIO(b"content of " + kwargs["Key"].encode())}


def test_the_boto3_reader_lists_every_page_of_the_bucket() -> None:
    client = FakeS3()
    reader = Boto3ObjectReader(cast("S3Client", client), "bronze")

    assert list(reader.list_keys("dlq/")) == ["dlq/a.parquet", "dlq/b.parquet"]
    assert client.calls == [{"Bucket": "bronze", "Prefix": "dlq/"}]


def test_the_boto3_reader_reads_object_bodies() -> None:
    client = FakeS3()
    reader = Boto3ObjectReader(cast("S3Client", client), "bronze")

    assert reader.read("dlq/a.parquet") == b"content of dlq/a.parquet"
    assert client.calls == [{"Bucket": "bronze", "Key": "dlq/a.parquet"}]


def test_quarantine_times_are_read_from_every_file() -> None:
    first = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    sink = io.BytesIO()
    pq.write_table(pa.table({"reason": ["a", "b"], "quarantined_at": [first, None]}), sink)
    store = MemoryObjects(
        {"dlq/dt=a/1.parquet": sink.getvalue(), "dlq/dt=a/2.parquet": parquet(["r"])}
    )
    counter = S3DlqCounter(store)

    assert counter.times() == [first]
    assert counter.counts() == {"a": 1, "b": 1, "r": 1}


def test_a_file_is_downloaded_only_once() -> None:
    reads: list[str] = []

    class Counting(MemoryObjects):
        def read(self, key: str) -> bytes:
            reads.append(key)
            return super().read(key)

    counter = S3DlqCounter(Counting({"dlq/1.parquet": parquet(["r"])}))
    counter.counts()
    counter.times()
    counter.counts()

    assert reads == ["dlq/1.parquet"]


def delivered(*offsets: int) -> bytes:
    sink = io.BytesIO()
    table = pa.table(
        {
            "reason": ["r"] * len(offsets),
            "topic": ["vane.f1.laps"] * len(offsets),
            "partition": [0] * len(offsets),
            "offset": list(offsets),
            "quarantined_at": [datetime(2026, 12, 10, tzinfo=UTC)] * len(offsets),
        }
    )
    pq.write_table(table, sink)
    return sink.getvalue()


def test_a_message_redelivered_to_the_queue_is_counted_once() -> None:
    store = MemoryObjects(
        {"dlq/dt=a/1-2.parquet": delivered(1, 2), "dlq/dt=a/1-3.parquet": delivered(1, 2, 3)}
    )
    counter = S3DlqCounter(store)

    assert counter.counts() == {"r": 3}
    assert len(counter.times()) == 3
