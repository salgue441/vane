"""The dead-letter replay's view of the bucket."""

import io
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol

import pyarrow.parquet as pq

from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.dlq import DlqRecord
from vane_consumer.domain.rules import LAPS_STREAM

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_DLQ_PREFIX = "dlq/"
_LAP_COLUMNS = ["id", "session_entry_id", "lap_number", "_op", "_lsn"]


class Bucket(Protocol):
    """One bucket, as the replay needs it."""

    def list_keys(self, prefix: str) -> Iterator[str]:
        """Yield every key under ``prefix``."""
        ...

    def read(self, key: str) -> bytes:
        """Return the content of ``key``."""
        ...

    def write(self, key: str, body: bytes) -> None:
        """Store ``body`` under ``key``."""
        ...


class Boto3Bucket:
    """A ``Bucket`` over a boto3 S3 client."""

    def __init__(self, client: "S3Client", name: str) -> None:
        """Use the bucket ``name`` through ``client``."""
        self._client = client
        self._name = name

    def list_keys(self, prefix: str) -> Iterator[str]:
        """Yield every key under ``prefix``, across result pages."""
        pages = self._client.get_paginator("list_objects_v2").paginate(
            Bucket=self._name, Prefix=prefix
        )
        for page in pages:
            for item in page.get("Contents", []):
                yield item["Key"]

    def read(self, key: str) -> bytes:
        """Return the content of ``key``."""
        return self._client.get_object(Bucket=self._name, Key=key)["Body"].read()

    def write(self, key: str, body: bytes) -> None:
        """Store ``body`` under ``key``."""
        self._client.put_object(Bucket=self._name, Key=key, Body=body)


def _parquet_keys(bucket: Bucket, prefix: str) -> Iterator[str]:
    return (key for key in bucket.list_keys(prefix) if key.endswith(".parquet"))


def _rows(bucket: Bucket, key: str, columns: list[str] | None = None) -> list[dict[str, Any]]:
    table = pq.ParquetFile(io.BytesIO(bucket.read(key))).read(columns)
    rows: list[dict[str, Any]] = table.to_pylist()
    return rows


class S3DlqArchive:
    """Reads the dead-letter Parquet objects. It has no way to change them."""

    def __init__(self, bucket: Bucket) -> None:
        """Read from ``bucket``."""
        self._bucket = bucket

    def keys(self) -> Iterator[str]:
        """Yield the key of every dead-letter object."""
        return _parquet_keys(self._bucket, _DLQ_PREFIX)

    def read(self, key: str) -> Sequence[DlqRecord]:
        """Return the records of one object."""
        return [DlqRecord(**row) for row in _rows(self._bucket, key)]


class S3ReplayLanding:
    """Writes recovered rows to Bronze in the consumer's own file format."""

    def __init__(self, bucket: Bucket, encoder: ParquetEncoder) -> None:
        """Write to ``bucket``."""
        self._bucket = bucket
        self._encoder = encoder

    def exists(self, key: str) -> bool:
        """Whether the object is there."""
        return key in self._bucket.list_keys(key)

    def write(self, key: str, batch: BronzeBatch) -> None:
        """Store the batch under ``key``."""
        self._bucket.write(key, self._encoder.encode(batch))


class S3LapHistory:
    """Reads the lap numbers already taken in Bronze."""

    def __init__(self, bucket: Bucket) -> None:
        """Read from ``bucket``."""
        self._bucket = bucket

    def laps(self) -> Iterator[tuple[str, Mapping[str, object]]]:
        """Yield ``(op, record)`` of every lap event, by LSN."""
        rows = [
            row
            for key in _parquet_keys(self._bucket, f"{LAPS_STREAM}/")
            for row in _rows(self._bucket, key, _LAP_COLUMNS)
        ]
        for row in sorted(rows, key=lambda r: r["_lsn"]):
            yield row["_op"], row
