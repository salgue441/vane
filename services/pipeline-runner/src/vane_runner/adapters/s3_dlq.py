"""Dead-letter statistics read from Parquet files in an S3-compatible bucket."""

import io
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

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


type _Origin = tuple[str, int, int] | tuple[str, int]


@dataclass(frozen=True, slots=True)
class _Letter:
    origin: _Origin
    reason: str
    quarantined_at: datetime | None


class S3DlqCounter:
    """Reads the dead-letter files, counting each quarantined message once.

    Delivery is at-least-once, so a message can be in the queue twice; it is
    recognised by the topic, partition and offset it came from. Dead-letter
    files never change, so each is downloaded once per process.
    """

    def __init__(self, objects: ObjectReader, prefix: str = DLQ_PREFIX) -> None:
        """Count the files under ``prefix`` of ``objects``."""
        self._objects = objects
        self._prefix = prefix
        self._read: dict[str, tuple[_Letter, ...]] = {}

    def counts(self) -> Mapping[str, int]:
        """Return messages per reason; empty when there are no dead-letter files.

        Raises:
            ValueError: A dead-letter file has no ``reason`` column.

        """
        return dict(Counter(letter.reason for letter in self._letters()))

    def times(self) -> list[datetime]:
        """Return when each message was quarantined, where the file says.

        Raises:
            ValueError: A dead-letter file has no ``reason`` column.

        """
        return [at for letter in self._letters() if (at := letter.quarantined_at) is not None]

    def _letters(self) -> Iterable[_Letter]:
        found: dict[_Origin, _Letter] = {}
        for key in self._objects.list_keys(self._prefix):
            if not key.endswith(".parquet"):
                continue
            if key not in self._read:
                self._read[key] = self._load(key)
            for letter in self._read[key]:
                found.setdefault(letter.origin, letter)
        return found.values()

    def _load(self, key: str) -> tuple[_Letter, ...]:
        table = pq.read_table(io.BytesIO(self._objects.read(key)))
        if "reason" not in table.column_names:
            raise ValueError(f"{key} has no reason column")
        return tuple(_letter(key, row, values) for row, values in enumerate(table.to_pylist()))


def _letter(key: str, row: int, values: Mapping[str, Any]) -> _Letter:
    try:
        origin: _Origin = (values["topic"], values["partition"], values["offset"])
    except KeyError:
        origin = (key, row)  # Without an origin, every row stands for itself.
    reason = values["reason"] if values["reason"] is not None else _UNKNOWN_REASON
    return _Letter(origin, reason, values.get("quarantined_at"))
