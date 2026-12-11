import json
from dataclasses import dataclass
from typing import Any

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.domain.envelope import Op
from vane_consumer.domain.errors import IngestAbortedError
from vane_consumer.domain.messages import RawMessage, TopicPartition
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.testing import (
    CIRCUITS,
    FakeBronzeSink,
    FakeClock,
    FakeDeadLetterSink,
    FakeSource,
    car_sample,
    circuit_row,
    envelope,
    message,
)
from vane_contracts.catalog import default_registry

P0 = TopicPartition(CIRCUITS, 0)


@dataclass
class Rig:
    service: IngestService
    source: FakeSource
    bronze: FakeBronzeSink
    dlq: FakeDeadLetterSink
    clock: FakeClock
    settings: StubSource
    store: SettingsStore[ConsumerSettings]


def build(messages: list[Any], poll_size: int = 100, **settings: Any) -> Rig:
    source = FakeSource(messages, poll_size)
    bronze, dlq, clock = FakeBronzeSink(), FakeDeadLetterSink(), FakeClock()
    registry = default_registry()
    stub = StubSource({"max_rows": 1, **settings})
    deps = IngestDeps(source, bronze, dlq, clock, registry, Normaliser.from_registry(registry))
    store = SettingsStore(ConsumerSettings, stub)
    return Rig(IngestService(deps, store), source, bronze, dlq, clock, stub, store)


def valid(offset: int, partition: int = 0, op: str = "c") -> Any:
    return message(offset, envelope(op, circuit_row(offset)), partition)


def test_a_valid_event_is_written_then_committed() -> None:
    rig = build([valid(0)])
    rig.service.run_once()
    assert list(rig.bronze.objects) == ["circuits/dt=2026-12-10/0-0-p0.parquet"]
    assert rig.source.commits == [{P0: 1}]


def test_the_written_row_carries_the_contract_values_and_metadata() -> None:
    rig = build([message(3, envelope("u", circuit_row(3), lsn=77))])
    rig.service.run_once()
    row = next(iter(rig.bronze.objects.values())).rows[0]
    assert (row.offset, row.op, row.lsn, row.contract_version) == (3, Op.UPDATE, 77, 1)
    assert row.source_ts_ms == 1_700_000_000_000
    assert row.ingested_at == rig.clock.now()
    assert row.values["name"] == "Ring 3"


def test_a_delete_lands_the_before_image() -> None:
    rig = build([message(0, envelope("d", circuit_row(9)))])
    rig.service.run_once()
    row = next(iter(rig.bronze.objects.values())).rows[0]
    assert row.op is Op.DELETE
    assert row.values["name"] == "Ring 9"


def test_nothing_is_written_or_committed_below_the_thresholds() -> None:
    rig = build([valid(0), valid(1)], max_rows=10, max_seconds=60)
    rig.service.run_once()
    assert rig.bronze.objects == {}
    assert rig.source.commits == []


def test_a_batch_is_flushed_once_it_is_old_enough() -> None:
    rig = build([valid(0)], max_rows=10, max_seconds=2.0)
    rig.service.run_once()
    rig.clock.advance(2.0)
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1
    assert rig.source.commits == [{P0: 1}]


def test_rows_are_batched_per_partition() -> None:
    rig = build([valid(0, 0), valid(0, 1), valid(1, 0)], max_rows=3)
    rig.service.run_once()
    assert sorted(rig.bronze.objects) == [
        "circuits/dt=2026-12-10/0-0-p1.parquet",
        "circuits/dt=2026-12-10/0-1-p0.parquet",
    ]
    assert rig.source.commits[-1] == {P0: 2, TopicPartition(CIRCUITS, 1): 1}


def test_a_contract_violation_goes_to_the_dlq_not_to_bronze() -> None:
    bad = {**circuit_row(1), "surprise": 1}
    rig = build([message(0, envelope("c", bad))])
    rig.service.run_once()
    record = rig.dlq.delivered[0].records[0]
    assert (record.reason, record.contract_version, record.stream) == (
        "unknown_field",
        1,
        "circuits",
    )
    assert (record.topic, record.partition, record.offset) == (CIRCUITS, 0, 0)
    assert json.loads(record.payload)["after"]["surprise"] == 1
    assert record.quarantined_at == rig.clock.now()
    assert rig.bronze.objects == {}
    assert rig.source.commits == [{P0: 1}]


def test_a_missing_field_is_quarantined_with_its_own_reason() -> None:
    row = circuit_row(1)
    del row["name"]
    rig = build([message(0, envelope("c", row))])
    rig.service.run_once()
    assert rig.dlq.delivered[0].records[0].reason == "missing_field"


def test_an_unknown_stream_is_quarantined_as_such() -> None:
    rig = build([message(0, envelope("c", circuit_row(1)), topic="vane.f1.nonsense")])
    rig.service.run_once()
    record = rig.dlq.delivered[0].records[0]
    assert (record.reason, record.stream, record.contract_version) == (
        "unknown_stream",
        "nonsense",
        None,
    )


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (b"garbage", "not_json"),
        (b"[1]", "not_an_object"),
        (b'{"after": {}}', "missing_op"),
        (b'{"op": "x"}', "unknown_op"),
        (b'{"op": "c", "after": null}', "malformed_envelope"),
    ],
)
def test_undecodable_bytes_get_distinct_reasons(value: bytes, reason: str) -> None:
    rig = build([message(0, value)])
    rig.service.run_once()
    record = rig.dlq.delivered[0].records[0]
    assert record.reason == reason
    assert record.contract_version is None
    assert record.payload == value.decode()
    assert rig.source.commits == [{P0: 1}]


def test_non_utf8_bytes_are_quarantined_with_a_lossy_payload() -> None:
    rig = build([message(0, b"\xff\xfe")])
    rig.service.run_once()
    assert rig.dlq.delivered[0].records[0].payload == "��"


def test_a_tombstone_is_skipped_and_committed_past() -> None:
    rig = build([message(0, None)])
    rig.service.run_once()
    assert rig.bronze.objects == {}
    assert rig.dlq.delivered == []
    assert rig.source.commits == [{P0: 1}]


def test_a_tombstone_behind_an_unwritten_row_waits_for_it() -> None:
    rig = build([valid(0), message(1, None)], max_rows=10, max_seconds=60)
    rig.service.run_once()
    assert rig.source.commits == []


def test_a_mixed_batch_commits_past_every_kind() -> None:
    messages = [valid(0), message(1, b"junk"), message(2, None), valid(3)]
    rig = build(messages, max_rows=3)
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1
    assert len(rig.dlq.delivered) == 1
    assert rig.source.commits[-1] == {P0: 4}


def test_a_failed_bronze_write_commits_nothing_and_keeps_the_batch() -> None:
    rig = build([valid(0)])
    rig.bronze.failures = 1
    rig.service.run_once()
    assert rig.source.commits == []
    assert rig.bronze.objects == {}


def test_a_failed_flush_is_retried_after_a_backoff_without_polling() -> None:
    rig = build([valid(0)], flush_retry_backoff_seconds=3.0)
    rig.bronze.failures = 1
    rig.service.run_once()
    polls = rig.source.polls
    rig.service.run_once()
    assert rig.clock.sleeps == [3.0]
    assert rig.source.polls == polls
    assert list(rig.bronze.objects) == ["circuits/dt=2026-12-10/0-0-p0.parquet"]
    assert rig.source.commits == [{P0: 1}]


def test_the_retried_batch_targets_the_same_object_key() -> None:
    rig = build([valid(0)])
    rig.bronze.failures = 2
    rig.service.run_once()
    rig.clock.advance(86400)
    rig.service.run_once()
    rig.service.run_once()
    assert [b.created_at for b in rig.bronze.attempts] == [rig.bronze.attempts[0].created_at] * 3
    assert list(rig.bronze.objects) == ["circuits/dt=2026-12-10/0-0-p0.parquet"]


def test_the_service_aborts_after_too_many_consecutive_failures() -> None:
    rig = build([valid(0)], max_flush_failures=2)
    rig.bronze.failures = 10
    rig.service.run_once()
    with pytest.raises(IngestAbortedError):
        rig.service.run_once()
    assert rig.source.commits == []


def test_a_success_resets_the_failure_count() -> None:
    rig = build([valid(0), valid(1)], max_flush_failures=2)
    rig.bronze.failures = 1
    rig.service.run_once()
    rig.service.run_once()
    rig.bronze.failures = 1
    rig.service.run_once()
    rig.service.run_once()
    assert rig.source.commits[-1] == {P0: 2}


def test_a_failed_dlq_send_blocks_the_commit() -> None:
    rig = build([message(0, b"junk")])
    rig.dlq.failures = 1
    rig.service.run_once()
    assert rig.source.commits == []
    rig.service.run_once()
    assert rig.source.commits == [{P0: 1}]


def test_a_failed_dlq_send_blocks_later_rows_that_were_written() -> None:
    rig = build([message(0, b"junk"), valid(1)], max_rows=2)
    rig.dlq.failures = 1
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1
    assert rig.source.commits == []


def test_a_failed_commit_is_retried_without_rewriting() -> None:
    rig = build([valid(0)])
    rig.source.commit_failures = 1
    rig.service.run_once()
    rig.service.run_once()
    assert len(rig.bronze.attempts) == 1
    assert rig.source.commits == [{P0: 1}]


def test_shutdown_flushes_commits_and_closes() -> None:
    rig = build([valid(0), valid(1)], max_rows=100, max_seconds=60)
    rig.service.run_once()
    assert rig.service.shutdown() is True
    assert rig.source.commits == [{P0: 2}]
    assert len(rig.bronze.objects) == 1
    assert rig.source.closed


def test_shutdown_with_a_failing_sink_closes_without_committing() -> None:
    rig = build([valid(0)], max_rows=100, max_seconds=60)
    rig.service.run_once()
    rig.bronze.failures = 1
    assert rig.service.shutdown() is False
    assert rig.source.commits == []
    assert rig.source.closed


def test_shutdown_after_an_abort_still_closes() -> None:
    rig = build([valid(0)], max_flush_failures=1)
    rig.bronze.failures = 1
    with pytest.raises(IngestAbortedError):
        rig.service.run_once()
    assert rig.service.shutdown() is True
    assert rig.source.commits == [{P0: 1}]
    assert rig.source.closed


def test_a_settings_reload_changes_flush_behaviour_on_the_next_iteration() -> None:
    rig = build([valid(0), valid(1), valid(2)], poll_size=1, max_rows=10, max_seconds=60)
    rig.service.run_once()
    assert rig.bronze.objects == {}
    rig.settings.replace({"max_rows": 2, "max_seconds": 60})
    rig.store.reload()
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1


def test_an_iteration_keeps_the_settings_it_started_with() -> None:
    rig = build([valid(0), valid(1)], max_rows=10, max_seconds=60)

    def reload_mid_iteration() -> None:
        rig.settings.replace({"max_rows": 1})
        rig.store.reload()

    rig.source.on_poll = reload_mid_iteration
    rig.service.run_once()
    assert rig.bronze.objects == {}
    rig.source.on_poll = None
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1


def test_a_reload_of_the_age_threshold_applies_to_buffered_rows() -> None:
    rig = build([valid(0)], max_rows=10, max_seconds=60)
    rig.service.run_once()
    rig.clock.advance(5)
    rig.settings.replace({"max_rows": 10, "max_seconds": 5})
    rig.store.reload()
    rig.service.run_once()
    assert len(rig.bronze.objects) == 1


def test_a_failed_dlq_send_still_commits_what_precedes_it() -> None:
    rig = build([valid(0), message(1, b"junk"), valid(2)], max_rows=3)
    rig.dlq.failures = 1
    rig.service.run_once()
    assert rig.source.commits == [{P0: 1}]


def test_a_failed_bronze_write_still_commits_the_quarantined_messages_before_it() -> None:
    rig = build([message(0, b"junk"), valid(1)], max_rows=2)
    rig.bronze.failures = 1
    rig.service.run_once()
    assert rig.source.commits == [{P0: 1}]


def sample(offset: int, **overrides: Any) -> RawMessage:
    return RawMessage(
        "vane.telemetry.car", 0, offset, None, json.dumps(car_sample(**overrides)).encode()
    )


def test_a_telemetry_sample_is_validated_and_landed_like_any_event() -> None:
    rig = build([sample(5)])
    rig.service.run_once()
    assert list(rig.bronze.objects) == ["telemetry_car/dt=2026-12-10/5-5-p0.parquet"]
    row = next(iter(rig.bronze.objects.values())).rows[0]
    assert (row.op, row.lsn, row.values["speed_kph"]) == (Op.CREATE, 5, 287)


def test_a_telemetry_sample_outside_physical_limits_is_quarantined() -> None:
    rig = build([sample(0, speed_kph=901), sample(1)], max_rows=2)
    rig.service.run_once()
    [record] = [r for batch in rig.dlq.delivered for r in batch.records]
    assert (record.stream, record.reason) == ("telemetry_car", "invalid_value")
    assert list(rig.bronze.objects) == ["telemetry_car/dt=2026-12-10/1-1-p0.parquet"]
