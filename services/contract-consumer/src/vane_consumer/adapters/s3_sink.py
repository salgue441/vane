"""Bronze sink that stores Parquet files in an S3-compatible bucket."""

from datetime import UTC
from typing import Protocol

from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.domain.bronze import BronzeBatch


class ObjectPutter(Protocol):
    """The part of an S3 client the sinks use."""

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> object:  # noqa: N803  (boto3 API)
        """Store ``Body`` under ``Key`` in ``Bucket``, replacing any object there."""
        ...


def bronze_key(batch: BronzeBatch) -> str:
    """Return the object key of a batch.

    One file per stream, partition and flush:
    ``<table>/dt=<ingestion date UTC>/<first offset>-<last offset>-p<partition>.parquet``.
    The date comes from when the batch was opened, so a retry keeps its key.
    """
    day = batch.created_at.astimezone(UTC).date().isoformat()
    offsets = f"{batch.first_offset}-{batch.last_offset}-p{batch.partition}"
    return f"{batch.stream}/dt={day}/{offsets}.parquet"


class S3ParquetSink:
    """Writes each batch as one Parquet object; rewriting a batch replaces it."""

    def __init__(self, client: ObjectPutter, bucket: str, encoder: ParquetEncoder) -> None:
        """Create a sink writing to ``bucket`` through ``client``."""
        self._client = client
        self._bucket = bucket
        self._encoder = encoder

    def write(self, batch: BronzeBatch) -> str:
        """Encode and store the batch, returning its key."""
        key = bronze_key(batch)
        self._client.put_object(Bucket=self._bucket, Key=key, Body=self._encoder.encode(batch))
        return key
