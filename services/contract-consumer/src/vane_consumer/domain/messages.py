"""Value types for messages read from the broker."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TopicPartition:
    """One partition of one topic."""

    topic: str
    partition: int


@dataclass(frozen=True, slots=True)
class RawMessage:
    """A broker record exactly as read: no decoding has been attempted.

    Attributes:
        topic: Topic the record was read from.
        partition: Partition within the topic.
        offset: Position of the record within the partition.
        key: Raw key bytes, if any.
        value: Raw value bytes, or None for a tombstone.

    """

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes | None

    @property
    def position(self) -> TopicPartition:
        """The partition this record belongs to."""
        return TopicPartition(self.topic, self.partition)
