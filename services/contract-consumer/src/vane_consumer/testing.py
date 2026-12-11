"""In-memory doubles and message builders for tests of code using the ports."""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord
from vane_consumer.domain.messages import RawMessage, TopicPartition

CIRCUITS = "vane.f1.circuits"


class FakeClock:
    """A clock that only moves when told to, and whose sleep advances it."""

    def __init__(self, start: datetime | None = None) -> None:
        """Start at ``start`` or at a fixed instant."""
        self._now = start or datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        """Return the current fake time."""
        return self._now

    def advance(self, seconds: float) -> None:
        """Move time forward."""
        self._now += timedelta(seconds=seconds)

    def sleep(self, seconds: float) -> None:
        """Record the wait and move time forward by it."""
        self.sleeps.append(seconds)
        self.advance(seconds)


class FakeSource:
    """Serves a fixed log in poll-sized chunks and records commits.

    ``commit_failures`` makes the next commits raise. ``on_poll`` runs at the
    start of every poll, for tests that change things mid-iteration.
    """

    def __init__(self, messages: Sequence[RawMessage] = (), poll_size: int = 100) -> None:
        """Serve ``messages`` in order, ``poll_size`` at a time."""
        self._messages = list(messages)
        self._poll_size = poll_size
        self._cursor = 0
        self.polls = 0
        self.commits: list[dict[TopicPartition, int]] = []
        self.commit_failures = 0
        self.closed = False
        self.on_poll: Callable[[], None] | None = None

    def append(self, *messages: RawMessage) -> None:
        """Add messages to the end of the served log."""
        self._messages.extend(messages)

    @property
    def drained(self) -> bool:
        """Whether every message has been served."""
        return self._cursor >= len(self._messages)

    def poll(self, timeout: float) -> Sequence[RawMessage]:  # noqa: ARG002  (port signature)
        """Return the next chunk of the log."""
        self.polls += 1
        if self.on_poll:
            self.on_poll()
        chunk = self._messages[self._cursor : self._cursor + self._poll_size]
        self._cursor += len(chunk)
        return chunk

    def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        """Record a commit, or raise while failures remain."""
        if self.commit_failures:
            self.commit_failures -= 1
            msg = "commit failed"
            raise ConnectionError(msg)
        self.commits.append(dict(offsets))

    def close(self) -> None:
        """Remember that the source was closed."""
        self.closed = True

    @property
    def committed(self) -> dict[TopicPartition, int]:
        """The latest committed position of every partition."""
        merged: dict[TopicPartition, int] = {}
        for commit in self.commits:
            merged.update(commit)
        return merged


class FakeBronzeSink:
    """Stores batches by their object key, with injectable failures."""

    def __init__(self) -> None:
        """Start empty and healthy."""
        self.objects: dict[str, BronzeBatch] = {}
        self.attempts: list[BronzeBatch] = []
        self.failures = 0

    def write(self, batch: BronzeBatch) -> str:
        """Store the batch under its idempotent key, or raise while failures remain."""
        self.attempts.append(batch)
        if self.failures:
            self.failures -= 1
            msg = "bronze write failed"
            raise ConnectionError(msg)
        key = (
            f"{batch.stream}/dt={batch.created_at:%Y-%m-%d}/"
            f"{batch.first_offset}-{batch.last_offset}-p{batch.partition}.parquet"
        )
        self.objects[key] = batch
        return key


class FakeDeadLetterSink:
    """Stores delivered batches, with injectable failures."""

    def __init__(self) -> None:
        """Start empty and healthy."""
        self.delivered: list[DeadLetterBatch] = []
        self.failures = 0

    def send(self, batch: DeadLetterBatch) -> None:
        """Keep the batch, or raise while failures remain."""
        if self.failures:
            self.failures -= 1
            msg = "dlq send failed"
            raise ConnectionError(msg)
        self.delivered.append(batch)


class FakeDlqArchive:
    """Dead-letter objects held in memory."""

    def __init__(self, contents: Mapping[str, Sequence[DlqRecord]]) -> None:
        """Serve ``contents``, key to records."""
        self.contents = dict(contents)

    def keys(self) -> Iterable[str]:
        """Return every key."""
        return list(self.contents)

    def read(self, key: str) -> Sequence[DlqRecord]:
        """Return the records stored under ``key``."""
        return self.contents[key]


class FakeReplayLanding:
    """Keeps replayed batches by key and counts the writes."""

    def __init__(self) -> None:
        """Start empty."""
        self.objects: dict[str, BronzeBatch] = {}
        self.writes = 0

    def exists(self, key: str) -> bool:
        """Whether something was written under ``key``."""
        return key in self.objects

    def write(self, key: str, batch: BronzeBatch) -> None:
        """Store the batch."""
        self.writes += 1
        self.objects[key] = batch


class FakeLapHistory:
    """A fixed list of lap events."""

    def __init__(self, events: Sequence[tuple[str, Mapping[str, object]]] = ()) -> None:
        """Serve ``events`` in order."""
        self._events = list(events)

    def laps(self) -> Iterable[tuple[str, Mapping[str, object]]]:
        """Return the events."""
        return self._events


def circuit_row(number: int) -> dict[str, Any]:
    """Build a complete, contract-valid circuits row image in Debezium wire form."""
    return {
        "id": f"00000000-0000-0000-0000-{number:012d}",
        "source_ref": f"circuit-{number}",
        "created_at": "2026-01-01T00:00:00.000000Z",
        "updated_at": "2026-01-01T00:00:00.000000Z",
        "reference": f"ring_{number}",
        "name": f"Ring {number}",
        "locality": None,
        "country": None,
        "country_code": None,
    }


def envelope(op: str, row: dict[str, Any], lsn: int = 1) -> bytes:
    """Encode a Debezium envelope around a row image."""
    before = row if op in ("u", "d") else None
    after = None if op == "d" else row
    source = {"lsn": lsn, "ts_ms": 1_700_000_000_000}
    body = {"before": before, "after": after, "op": op, "source": source, "ts_ms": 1}
    return json.dumps(body).encode()


def message(
    offset: int,
    value: bytes | None,
    partition: int = 0,
    topic: str = CIRCUITS,
) -> RawMessage:
    """Build a raw message with a null key."""
    return RawMessage(topic, partition, offset, None, value)


def car_sample(**overrides: object) -> dict[str, Any]:
    """Build a contract-valid car telemetry message."""
    sample: dict[str, Any] = {
        "session_id": "00000000-0000-0000-0000-00000000005e",
        "driver_id": "00000000-0000-0000-0000-0000000000d1",
        "recorded_at": "2024-03-09T17:14:05.123000+00:00",
        "lap_number": 7,
        "speed_kph": 287,
        "rpm": 11_250,
        "gear": 7,
        "throttle_pct": 100,
        "brake_pct": 0,
        "drs": 12,
    }
    return sample | overrides
