"""Port for reading change events from the broker."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from vane_consumer.domain.messages import RawMessage, TopicPartition


class EventSource(Protocol):
    """A source of raw messages with explicit offset commits."""

    def poll(self, timeout: float) -> Sequence[RawMessage]:
        """Return the next messages, waiting up to ``timeout`` seconds.

        Messages of one partition are returned in offset order. An empty
        sequence means nothing arrived in time.
        """
        ...

    def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        """Durably record that every message below each offset is handled.

        Each value is the offset of the next message to read. Must raise if
        the commit did not succeed.
        """
        ...

    def close(self) -> None:
        """Release the connection without committing anything."""
        ...
