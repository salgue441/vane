"""Rows and batches destined for the Bronze layer."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from vane_consumer.domain.envelope import Op
from vane_consumer.domain.messages import TopicPartition


@dataclass(frozen=True, slots=True)
class BronzeRow:
    """A validated change event with its metadata.

    Attributes:
        offset: Broker offset of the message the row came from.
        op: Kind of change; for a delete, ``values`` is the before image.
        lsn: Postgres log sequence number.
        source_ts_ms: Commit time at the source in epoch milliseconds.
        contract_version: Version of the contract the row satisfied.
        ingested_at: When the consumer accepted the message.
        values: Contract field values, typed as the contract parsed them.

    """

    offset: int
    op: Op
    lsn: int
    source_ts_ms: int
    contract_version: int
    ingested_at: datetime
    values: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class BronzeBatch:
    """Rows of one stream read from one partition, written as one object.

    Attributes:
        stream: Stream (table) the rows belong to.
        topic: Topic the rows were read from.
        partition: Partition the rows were read from.
        created_at: When the first row was buffered; fixes the date partition
            so a retried write targets the same object.
        rows: The rows, in offset order; never empty.

    """

    stream: str
    topic: str
    partition: int
    created_at: datetime
    rows: tuple[BronzeRow, ...]

    def __post_init__(self) -> None:
        """Reject an empty batch."""
        if not self.rows:
            msg = "a batch needs at least one row"
            raise ValueError(msg)

    @property
    def first_offset(self) -> int:
        """Offset of the first row."""
        return self.rows[0].offset

    @property
    def last_offset(self) -> int:
        """Offset of the last row."""
        return self.rows[-1].offset

    @property
    def position(self) -> TopicPartition:
        """The partition the rows were read from."""
        return TopicPartition(self.topic, self.partition)
