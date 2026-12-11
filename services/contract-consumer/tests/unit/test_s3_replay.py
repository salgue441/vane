import io
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import batched
from typing import Any, cast

from vane_consumer.adapters.dlq import S3DeadLetterSink
from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.adapters.s3_replay import (
    Boto3Bucket,
    S3DlqArchive,
    S3LapHistory,
    S3ReplayLanding,
)
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord
from vane_consumer.domain.envelope import Op
from vane_contracts.catalog import default_registry

AT = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


class MemoryBucket:
    """A bucket held in memory."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def list_keys(self, prefix: str) -> Iterator[str]:
        yield from sorted(k for k in self.objects if k.startswith(prefix))

    def read(self, key: str) -> bytes:
        return self.objects[key]

    def write(self, key: str, body: bytes) -> None:
        self.objects[key] = body

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> object:  # noqa: ARG002, N803
        self.write(Key, Body)
        return {}


class PagedClient:
    """The S3 client calls ``Boto3Bucket`` makes, two keys to a page."""

    def __init__(self) -> None:
        self.bucket = MemoryBucket()

    def get_paginator(self, _operation: str) -> "PagedClient":
        return self

    def paginate(self, *, Bucket: str, Prefix: str) -> Iterator[dict[str, Any]]:  # noqa: ARG002, N803
        for page in batched(self.bucket.list_keys(Prefix), 2, strict=False):
            yield {"Contents": [{"Key": key} for key in page]}
        yield {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: ARG002, N803
        return {"Body": io.BytesIO(self.bucket.read(Key))}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> object:  # noqa: ARG002, N803
        self.bucket.write(Key, Body)
        return {}


def letter(offset: int) -> DlqRecord:
    return DlqRecord("laps", None, "not_json", "detail", "{", "vane.f1.laps", 0, offset, AT)


def lap_batch(offset: int, lsn: int, number: int) -> BronzeBatch:
    values: dict[str, Any] = {
        "id": f"00000000-0000-0000-0000-{offset:012d}",
        "source_ref": "lap",
        "created_at": AT,
        "updated_at": AT,
        "session_entry_id": "00000000-0000-0000-0000-00000000000e",
        "lap_number": number,
        "position": None,
        "lap_time_ms": 90_000,
        "is_deleted": False,
    }
    row = BronzeRow(offset, Op.CREATE, lsn, 1, 1, AT, values)
    return BronzeBatch("laps", "vane.f1.laps", 0, AT, (row,))


def landing(bucket: MemoryBucket) -> S3ReplayLanding:
    return S3ReplayLanding(bucket, ParquetEncoder.from_registry(default_registry()))


def test_the_archive_reads_back_what_the_sink_wrote() -> None:
    bucket = MemoryBucket()
    for offset in range(5):
        batch = DeadLetterBatch("vane.f1.laps", 0, AT, (letter(offset),))
        S3DeadLetterSink(bucket, "bronze").send(batch)
    bucket.objects["dlq/notes.txt"] = b"ignored"

    archive = S3DlqArchive(bucket)

    keys = list(archive.keys())
    assert len(keys) == 5
    assert [r for key in keys for r in archive.read(key)] == [letter(n) for n in range(5)]


def test_landing_knows_which_objects_exist() -> None:
    bucket = MemoryBucket()
    target = landing(bucket)

    assert not target.exists("laps/dt=2026-12-10/replay-a.parquet")
    target.write("laps/dt=2026-12-10/replay-a.parquet", lap_batch(1, 1, 1))

    assert target.exists("laps/dt=2026-12-10/replay-a.parquet")
    assert not target.exists("laps/dt=2026-12-10/replay")


def test_the_lap_history_is_read_oldest_first() -> None:
    bucket = MemoryBucket()
    target = landing(bucket)
    target.write("laps/dt=2026-12-10/b.parquet", lap_batch(2, 20, 2))
    target.write("laps/dt=2026-12-10/a.parquet", lap_batch(1, 10, 1))

    found = [(op, record["lap_number"]) for op, record in S3LapHistory(bucket).laps()]

    assert found == [("c", 1), ("c", 2)]


def test_an_empty_bucket_has_no_history() -> None:
    assert list(S3LapHistory(MemoryBucket()).laps()) == []


def test_the_boto3_bucket_lists_every_page_and_round_trips_objects() -> None:
    bucket = Boto3Bucket(cast("Any", PagedClient()), "bronze")
    for number in range(5):
        bucket.write(f"dlq/{number}.parquet", str(number).encode())

    assert len(list(bucket.list_keys("dlq/"))) == 5
    assert bucket.read("dlq/3.parquet") == b"3"
