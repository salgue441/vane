"""Dead-letter statistics read from Parquet files in an S3-compatible bucket."""

import io
from collections import Counter
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

import pyarrow.parquet as pq

from vane_runner.ports.objects import ObjectReader

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

DLQ_PREFIX = "dlq/"
_UNKNOWN_REASON = "unknown"


class Boto3ObjectReader:
    """An ``ObjectReader`` over one bucket, using a boto3 S3 client."""

    def __init__(self, client: "S3Client", bucket: str) -> None:
        """Read from ``bucket`` with ``client``."""
        self._client = client
        self._bucket = bucket

    def list_keys(self, prefix: str) -> Iterator[str]:
        """Yield every key under ``prefix``, across result pages."""
        pages = self._client.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket, Prefix=prefix
        )
        for page in pages:
            for item in page.get("Contents", []):
                yield item["Key"]

    def read(self, key: str) -> bytes:
        """Return the content of ``key``."""
        return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()


class S3DlqCounter:
    """Counts dead-letter Parquet rows by their ``reason`` column."""

    def __init__(self, objects: ObjectReader, prefix: str = DLQ_PREFIX) -> None:
        """Count the files under ``prefix`` of ``objects``."""
        self._objects = objects
        self._prefix = prefix

    def counts(self) -> Mapping[str, int]:
        """Return rows per reason; empty when there are no dead-letter files.

        Raises:
            ValueError: A dead-letter file has no ``reason`` column.

        """
        totals: Counter[str] = Counter()
        for key in self._objects.list_keys(self._prefix):
            if key.endswith(".parquet"):
                totals.update(self._reasons(key))
        return dict(totals)

    def _reasons(self, key: str) -> Iterator[str]:
        table = pq.read_table(io.BytesIO(self._objects.read(key)))
        if "reason" not in table.column_names:
            raise ValueError(f"{key} has no reason column")
        for reason in table.column("reason").to_pylist():
            yield reason if reason is not None else _UNKNOWN_REASON
