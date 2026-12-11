"""Records of messages that were quarantined instead of landed."""

from dataclasses import dataclass
from datetime import datetime

from vane_consumer.domain.messages import TopicPartition


@dataclass(frozen=True, slots=True)
class DlqRecord:
    """One quarantined message.

    Attributes:
        stream: Stream derived from the topic.
        contract_version: Contract version the payload was checked against,
            or None when it never got that far.
        reason: A ``ViolationReason``, ``DecodeReason`` or ``DomainReason`` value.
        detail: Offending field paths or a short explanation, never values.
        payload: The original message value as text.
        topic: Topic the message was read from.
        partition: Partition the message was read from.
        offset: Offset of the message.
        quarantined_at: When the consumer quarantined the message.

    """

    stream: str
    contract_version: int | None
    reason: str
    detail: str
    payload: str
    topic: str
    partition: int
    offset: int
    quarantined_at: datetime


@dataclass(frozen=True, slots=True)
class DeadLetterBatch:
    """Quarantined messages of one partition, delivered together.

    Attributes:
        topic: Topic the messages were read from.
        partition: Partition the messages were read from.
        created_at: When the first record was buffered; fixes the date
            partition so a retried delivery targets the same object.
        records: The records in offset order; never empty.

    """

    topic: str
    partition: int
    created_at: datetime
    records: tuple[DlqRecord, ...]

    def __post_init__(self) -> None:
        """Reject an empty batch."""
        if not self.records:
            msg = "a dead letter batch needs at least one record"
            raise ValueError(msg)

    @property
    def first_offset(self) -> int:
        """Offset of the first record."""
        return self.records[0].offset

    @property
    def last_offset(self) -> int:
        """Offset of the last record."""
        return self.records[-1].offset

    @property
    def position(self) -> TopicPartition:
        """The partition the messages were read from."""
        return TopicPartition(self.topic, self.partition)
