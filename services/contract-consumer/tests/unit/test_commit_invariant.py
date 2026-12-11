"""Property test of the core invariant: never commit past a message that is not durable."""

from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import Enum, auto
from itertools import cycle

from hypothesis import given, settings
from hypothesis import strategies as st

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.dlq import DeadLetterBatch
from vane_consumer.domain.errors import IngestAbortedError
from vane_consumer.domain.messages import RawMessage, TopicPartition
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.testing import (
    FakeBronzeSink,
    FakeClock,
    FakeDeadLetterSink,
    FakeSource,
    circuit_row,
    envelope,
    message,
)
from vane_contracts.catalog import default_registry


class Kind(Enum):
    VALID = auto()
    INVALID = auto()
    UNDECODABLE = auto()
    TOMBSTONE = auto()


def build_value(kind: Kind, offset: int) -> bytes | None:
    if kind is Kind.VALID:
        return envelope("c", circuit_row(offset))
    if kind is Kind.INVALID:
        return envelope("c", {**circuit_row(offset), "surprise": 1})
    if kind is Kind.UNDECODABLE:
        return b"garbage"
    return None


class Flaky:
    """Fails according to a repeating script of booleans, and can be healed."""

    def __init__(self, script: list[bool]) -> None:
        self._script: Iterator[bool] = cycle(script or [False])
        self.healed = False

    def should_fail(self) -> bool:
        return not self.healed and next(self._script)


class FlakyBronze(FakeBronzeSink):
    def __init__(self, flaky: Flaky) -> None:
        super().__init__()
        self._flaky = flaky

    def write(self, batch: BronzeBatch) -> str:
        self.failures = 1 if self._flaky.should_fail() else 0
        return super().write(batch)


class FlakyDlq(FakeDeadLetterSink):
    def __init__(self, flaky: Flaky) -> None:
        super().__init__()
        self._flaky = flaky

    def send(self, batch: DeadLetterBatch) -> None:
        self.failures = 1 if self._flaky.should_fail() else 0
        super().send(batch)


class CheckingSource(FakeSource):
    """Verifies the invariant at the moment of every commit."""

    def __init__(
        self,
        log: list[tuple[RawMessage, Kind]],
        poll_size: int,
        flaky: Flaky,
        durable: "Durable",
    ) -> None:
        super().__init__([m for m, _ in log], poll_size)
        self.kinds = {(m.topic, m.partition, m.offset): kind for m, kind in log}
        self._flaky = flaky
        self._durable = durable
        self.last: dict[TopicPartition, int] = {}
        # Recorded, not asserted: the service under test would swallow an exception raised here.
        self.violations: list[str] = []

    def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        self.commit_failures = 1 if self._flaky.should_fail() else 0
        super().commit(offsets)
        for partition, position in offsets.items():
            if position < self.last.get(partition, 0):
                self.violations.append(f"commit went backwards on {partition}")
            self.last[partition] = position
            self._assert_handled_below(partition, position)

    def _assert_handled_below(self, partition: TopicPartition, position: int) -> None:
        for (topic, part, offset), kind in self.kinds.items():
            if (topic, part) != (partition.topic, partition.partition) or offset >= position:
                continue
            if not self._durable.handled(partition, offset, kind):
                self.violations.append(f"committed {position} but {kind.name} at {offset}")


@dataclass
class Durable:
    bronze: FakeBronzeSink
    dlq: FakeDeadLetterSink

    def handled(self, partition: TopicPartition, offset: int, kind: Kind) -> bool:
        if kind is Kind.TOMBSTONE:
            return True
        if kind is Kind.VALID:
            return offset in self.bronze_offsets(partition)
        return offset in self.dlq_offsets(partition)

    def bronze_offsets(self, partition: TopicPartition) -> set[int]:
        return {
            row.offset
            for batch in self.bronze.objects.values()
            if batch.position == partition
            for row in batch.rows
        }

    def dlq_offsets(self, partition: TopicPartition) -> set[int]:
        return {r.offset for b in self.dlq.delivered if b.position == partition for r in b.records}


@st.composite
def logs(draw: st.DrawFn) -> list[tuple[RawMessage, Kind]]:
    partitions = draw(st.integers(1, 3))
    entries = draw(st.lists(st.tuples(st.integers(0, partitions - 1), st.sampled_from(Kind))))
    next_offset: dict[int, int] = defaultdict(int)
    log: list[tuple[RawMessage, Kind]] = []
    for partition, kind in entries:
        offset = next_offset[partition]
        next_offset[partition] += draw(st.integers(1, 2))
        log.append((message(offset, build_value(kind, offset), partition), kind))
    return log


scripts = st.lists(st.booleans(), max_size=6)


@dataclass(frozen=True)
class Scenario:
    log: list[tuple[RawMessage, Kind]]
    poll_size: int
    max_rows: int
    max_seconds: int
    max_failures: int
    bronze_script: list[bool]
    dlq_script: list[bool]
    commit_script: list[bool]


scenarios = st.builds(
    Scenario,
    log=logs(),
    poll_size=st.integers(1, 5),
    max_rows=st.integers(1, 6),
    max_seconds=st.integers(1, 3),
    max_failures=st.integers(1, 6),
    bronze_script=scripts,
    dlq_script=scripts,
    commit_script=scripts,
)


@settings(max_examples=300, deadline=None)
@given(scenario=scenarios)
def test_an_offset_is_committed_only_after_everything_below_it_is_durable(
    scenario: Scenario,
) -> None:
    log, max_seconds = scenario.log, scenario.max_seconds
    flaky = [
        Flaky(scenario.bronze_script),
        Flaky(scenario.dlq_script),
        Flaky(scenario.commit_script),
    ]
    bronze, dlq = FlakyBronze(flaky[0]), FlakyDlq(flaky[1])
    durable = Durable(bronze, dlq)
    source = CheckingSource(log, scenario.poll_size, flaky[2], durable)
    clock = FakeClock()
    registry = default_registry()
    store = SettingsStore(
        ConsumerSettings,
        StubSource(
            {
                "max_rows": scenario.max_rows,
                "max_seconds": max_seconds,
                "max_flush_failures": scenario.max_failures,
                "flush_retry_backoff_seconds": 0,
            }
        ),
    )
    deps = IngestDeps(source, bronze, dlq, clock, registry, Normaliser.from_registry(registry))
    service = IngestService(deps, store)

    for _ in range(200):
        clock.advance(1)
        try:
            service.run_once()
        except IngestAbortedError:
            break

    for item in flaky:
        item.healed = True
    for _ in range(200):
        clock.advance(max_seconds)
        service.run_once()
        if source.drained and service._batcher.is_empty:
            break
    assert service.shutdown()

    assert source.violations == []
    expected: dict[TopicPartition, int] = {}
    for raw, _ in log:
        expected[raw.position] = raw.offset + 1
    assert source.committed == expected
    valid = sorted((m.partition, m.offset) for m, kind in log if kind is Kind.VALID)
    landed = sorted((b.partition, row.offset) for b in bronze.objects.values() for row in b.rows)
    assert landed == valid
