"""The ingest use case: poll, decode, validate, buffer, deliver, commit.

Change events and telemetry samples differ only in how they are decoded.

At-least-once delivery rests on one rule: an offset is committed only once
every message up to it is durably handled, meaning written to Bronze, delivered
to the dead letter sink, or deliberately skipped as a tombstone. The
``OffsetTracker`` enforces it; this service only reports outcomes to it.

Failure policy: when a Bronze write, a dead letter delivery or a commit
fails, nothing is committed past the failure and the buffered items are kept.
The service stops polling, waits ``flush_retry_backoff_seconds`` and retries
the same delivery on each iteration. After ``max_flush_failures`` consecutive
failures it raises ``IngestAbortedError`` so the process can stop cleanly and
let the broker redeliver from the last commit.
"""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vane_config.domain.store import SettingsStore
from vane_consumer.domain.batch import Batcher
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.decoding import MessageDecoder, TopicDecoder
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord
from vane_consumer.domain.envelope import CdcEvent, Tombstone, Undecodable
from vane_consumer.domain.errors import IngestAbortedError
from vane_consumer.domain.messages import RawMessage
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.offsets import OffsetTracker
from vane_consumer.domain.rules import LapNumberRule
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.ports.clock import Clock
from vane_consumer.ports.metrics import ConsumerMetrics, NullMetrics
from vane_consumer.ports.sinks import BronzeSink, DeadLetterSink
from vane_consumer.ports.source import EventSource
from vane_contracts.domain.registry import ContractRegistry
from vane_contracts.domain.result import Valid

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IngestDeps:
    """The collaborators of the ingest service."""

    source: EventSource
    bronze: BronzeSink
    dead_letters: DeadLetterSink
    clock: Clock
    registry: ContractRegistry
    normaliser: Normaliser
    metrics: ConsumerMetrics = field(default_factory=NullMetrics)


@dataclass(frozen=True, slots=True)
class _Rejection:
    stream: str
    version: int | None
    reason: str
    detail: str


class IngestService:
    """Moves change events from the broker to Bronze, one iteration at a time."""

    def __init__(self, deps: IngestDeps, store: SettingsStore[ConsumerSettings]) -> None:
        """Create a service with an empty buffer."""
        self._deps = deps
        self._store = store
        self._batcher = Batcher()
        self._tracker = OffsetTracker()
        self._lap_numbers = LapNumberRule()
        self._failures = 0

    def run_once(self) -> None:
        """Run one iteration with the settings snapshot in force at its start.

        Raises:
            IngestAbortedError: Delivery failed too many times in a row.

        """
        settings = self._store.current()
        if self._failures:
            self._deps.clock.sleep(settings.flush_retry_backoff_seconds)
        else:
            self._ingest(settings)
        if self._flush_due(settings):
            self._flush(settings)

    def shutdown(self) -> bool:
        """Deliver what is buffered, commit, and close the source.

        Returns:
            True when everything buffered was delivered and committed; False
            when delivery failed, in which case only the durable prefix was
            committed and the broker will redeliver the rest.

        """
        failure = self._try_flush()
        self._deps.source.close()
        if failure is not None:
            logger.error(
                "final flush failed; uncommitted messages will be redelivered", exc_info=failure
            )
        return failure is None

    def _ingest(self, settings: ConsumerSettings) -> None:
        messages = self._deps.source.poll(settings.poll_timeout_seconds)
        now = self._deps.clock.now()
        decoder = TopicDecoder(settings.topic_prefix, settings.telemetry_topic_prefix)
        for raw in messages:
            self._handle(raw, now, decoder)

    def _handle(self, raw: RawMessage, now: datetime, decoder: MessageDecoder) -> None:
        self._tracker.track(raw.position, raw.offset)
        decoded = decoder.decode(raw)
        if isinstance(decoded, Tombstone):
            self._tracker.resolve(raw.position, raw.offset)
        elif isinstance(decoded, Undecodable):
            rejection = _Rejection(decoded.stream, None, decoded.reason.value, decoded.detail)
            self._quarantine(raw, rejection, now)
        else:
            self._validate(raw, decoded, now)

    def _validate(self, raw: RawMessage, event: CdcEvent, now: datetime) -> None:
        payload = self._deps.normaliser.normalise(event.stream, event.record)
        result = self._deps.registry.validate(event.stream, payload)
        if not isinstance(result, Valid):
            rejection = _Rejection(
                result.stream, result.version, result.reason.value, result.detail
            )
            self._quarantine(raw, rejection, now)
            return
        row = _row(raw, event, result, now)
        broken = self._lap_numbers.check(event.stream, event.op, row.values)
        if broken:
            rejection = _Rejection(event.stream, result.version, broken.reason, broken.detail)
            self._quarantine(raw, rejection, now)
        else:
            self._batcher.add_row(event.stream, raw.topic, raw.partition, row, now)

    def _quarantine(self, raw: RawMessage, rejection: _Rejection, now: datetime) -> None:
        text = (raw.value or b"").decode("utf-8", errors="replace")
        record = DlqRecord(
            rejection.stream,
            rejection.version,
            rejection.reason,
            rejection.detail,
            text,
            raw.topic,
            raw.partition,
            raw.offset,
            now,
        )
        self._batcher.add_dead(record, now)

    def _flush_due(self, settings: ConsumerSettings) -> bool:
        if self._failures:
            return True
        now = self._deps.clock.now()
        if self._batcher.is_empty:
            return bool(self._tracker.ready())
        return self._batcher.should_flush(now, settings.max_rows, settings.max_seconds)

    def _flush(self, settings: ConsumerSettings) -> None:
        failure = self._try_flush()
        if failure is None:
            self._failures = 0
            return
        self._failures += 1
        logger.error("flush failed (%d in a row)", self._failures, exc_info=failure)
        if self._failures >= settings.max_flush_failures:
            msg = f"delivery failed {self._failures} times in a row"
            raise IngestAbortedError(msg) from failure

    def _try_flush(self) -> Exception | None:
        """Deliver and commit; commit whatever is durable even if delivery failed."""
        if self._batcher.is_empty and not self._tracker.ready():
            return None
        started = self._deps.clock.now()
        failure: Exception | None = None
        try:
            self._deliver()
        except Exception as error:
            failure = error
        try:
            self._commit()
        except Exception as error:
            failure = failure or error
        self._deps.metrics.flushed((self._deps.clock.now() - started).total_seconds())
        if failure is not None:
            self._deps.metrics.flush_failed()
        return failure

    def _deliver(self) -> None:
        """Deliver every buffered group, so one failing sink does not stall the other.

        Raises:
            ExceptionGroup: One or more groups could not be delivered; those
                groups stay buffered and their offsets stay unresolved.

        """
        failures: list[Exception] = []
        for dead in self._batcher.dead_letters():
            _collect(failures, self._deliver_dead, dead)
        for batch in self._batcher.batches():
            _collect(failures, self._deliver_batch, batch)
        if failures:
            msg = "delivery failed"
            raise ExceptionGroup(msg, failures)

    def _deliver_dead(self, dead: DeadLetterBatch) -> None:
        self._deps.dead_letters.send(dead)
        self._batcher.discard_dead(dead)
        reasons = Counter((record.stream, record.reason) for record in dead.records)
        for (stream, reason), count in reasons.items():
            self._deps.metrics.quarantined(stream, reason, count)
        for record in dead.records:
            self._tracker.resolve(dead.position, record.offset)

    def _deliver_batch(self, batch: BronzeBatch) -> None:
        self._deps.bronze.write(batch)
        self._batcher.discard_batch(batch)
        self._deps.metrics.validated(batch.stream, len(batch.rows))
        for row in batch.rows:
            self._tracker.resolve(batch.position, row.offset)

    def _commit(self) -> None:
        positions = self._tracker.ready()
        if positions:
            self._deps.source.commit(positions)
            self._tracker.confirm(positions)


def _collect[T](failures: list[Exception], deliver: Callable[[T], None], item: T) -> None:
    try:
        deliver(item)
    except Exception as error:
        logger.exception("delivery failed")
        failures.append(error)


def _row(raw: RawMessage, event: CdcEvent, valid: Valid, now: datetime) -> BronzeRow:
    values: dict[str, Any] = valid.record.model_dump()
    return BronzeRow(
        offset=raw.offset,
        op=event.op,
        lsn=event.lsn,
        source_ts_ms=event.source_ts_ms,
        contract_version=valid.version,
        ingested_at=now,
        values=values,
    )
