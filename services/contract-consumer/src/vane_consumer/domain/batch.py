"""Buffer that accumulates validated rows and quarantined messages until a flush."""

from dataclasses import dataclass, field
from datetime import datetime

from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord

type _RowKey = tuple[str, str, int]
type _DeadKey = tuple[str, int]


@dataclass(slots=True)
class _Group[T]:
    created_at: datetime
    items: list[T] = field(default_factory=list)


class Batcher:
    """Groups buffered items per stream and partition.

    Thresholds are arguments of ``should_flush`` rather than state, so the
    caller can pin a settings snapshot per iteration and a reload takes effect
    on the next one.
    """

    def __init__(self) -> None:
        """Start empty."""
        self._rows: dict[_RowKey, _Group[BronzeRow]] = {}
        self._dead: dict[_DeadKey, _Group[DlqRecord]] = {}

    @property
    def size(self) -> int:
        """Number of buffered rows and quarantined messages."""
        rows = sum(len(group.items) for group in self._rows.values())
        return rows + sum(len(group.items) for group in self._dead.values())

    @property
    def is_empty(self) -> bool:
        """Whether nothing is buffered."""
        return not self._rows and not self._dead

    def add_row(
        self, stream: str, topic: str, partition: int, row: BronzeRow, now: datetime
    ) -> None:
        """Buffer a validated row."""
        group = self._rows.setdefault((stream, topic, partition), _Group(now))
        group.items.append(row)

    def add_dead(self, record: DlqRecord, now: datetime) -> None:
        """Buffer a quarantined message."""
        group = self._dead.setdefault((record.topic, record.partition), _Group(now))
        group.items.append(record)

    def should_flush(self, now: datetime, max_rows: int, max_seconds: float) -> bool:
        """Report whether the size or age threshold has been reached."""
        if self.is_empty:
            return False
        if self.size >= max_rows:
            return True
        return (now - self._oldest()).total_seconds() >= max_seconds

    def batches(self) -> list[BronzeBatch]:
        """Return the buffered rows as one batch per stream and partition."""
        return [
            BronzeBatch(stream, topic, partition, group.created_at, tuple(group.items))
            for (stream, topic, partition), group in self._rows.items()
        ]

    def dead_letters(self) -> list[DeadLetterBatch]:
        """Return the quarantined messages as one batch per partition."""
        return [
            DeadLetterBatch(topic, partition, group.created_at, tuple(group.items))
            for (topic, partition), group in self._dead.items()
        ]

    def discard_batch(self, batch: BronzeBatch) -> None:
        """Forget a batch once it has been written."""
        del self._rows[(batch.stream, batch.topic, batch.partition)]

    def discard_dead(self, batch: DeadLetterBatch) -> None:
        """Forget quarantined messages once they have been delivered."""
        del self._dead[(batch.topic, batch.partition)]

    def _oldest(self) -> datetime:
        stamps = [g.created_at for g in self._rows.values()]
        stamps += [g.created_at for g in self._dead.values()]
        return min(stamps)
