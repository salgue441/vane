"""Tracks which polled messages are durably handled, per partition.

A message is handled once it has been written to Bronze, written to the dead
letter sink, or deliberately skipped. The position that may be committed for
a partition is one past the last message of the longest run of handled
messages that starts at the oldest unhandled one, so a commit never covers a
message that is still waiting for a durable write.
"""

from collections import deque

from vane_consumer.domain.messages import TopicPartition


class OffsetTracker:
    """Per-partition bookkeeping of in-flight and handled offsets."""

    def __init__(self) -> None:
        """Start with nothing in flight."""
        self._order: dict[TopicPartition, deque[int]] = {}
        self._resolved: dict[TopicPartition, dict[int, bool]] = {}
        self._ready: dict[TopicPartition, int] = {}

    @property
    def pending(self) -> int:
        """Number of tracked messages that are not handled yet."""
        return sum(not done for states in self._resolved.values() for done in states.values())

    def track(self, partition: TopicPartition, offset: int) -> None:
        """Register a polled message as in flight; a repeat is ignored."""
        states = self._resolved.setdefault(partition, {})
        if offset in states:
            return
        states[offset] = False
        self._order.setdefault(partition, deque()).append(offset)

    def resolve(self, partition: TopicPartition, offset: int) -> None:
        """Mark a tracked message as durably handled and advance the position."""
        states = self._resolved[partition]
        states[offset] = True
        self._advance(partition)

    def ready(self) -> dict[TopicPartition, int]:
        """Return the positions that are safe to commit.

        The same positions are returned until ``confirm`` acknowledges them.
        """
        return dict(self._ready)

    def confirm(self, committed: dict[TopicPartition, int]) -> None:
        """Forget positions that the broker has acknowledged."""
        for partition, position in committed.items():
            if self._ready.get(partition) == position:
                del self._ready[partition]

    def _advance(self, partition: TopicPartition) -> None:
        order = self._order[partition]
        states = self._resolved[partition]
        while order and states[order[0]]:
            offset = order.popleft()
            del states[offset]
            self._ready[partition] = offset + 1
