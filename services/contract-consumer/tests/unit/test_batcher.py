from datetime import UTC, datetime, timedelta

from vane_consumer.domain.batch import Batcher
from vane_consumer.domain.bronze import BronzeRow
from vane_consumer.domain.dlq import DlqRecord
from vane_consumer.domain.envelope import Op

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def row(offset: int, now: datetime = T0) -> BronzeRow:
    return BronzeRow(offset, Op.CREATE, 1, 1, 1, now, {"id": str(offset)})


def dead(offset: int, partition: int = 0, now: datetime = T0) -> DlqRecord:
    return DlqRecord(
        stream="circuits",
        contract_version=None,
        reason="not_json",
        detail="x",
        payload="garbage",
        topic="vane.f1.circuits",
        partition=partition,
        offset=offset,
        quarantined_at=now,
    )


def test_an_empty_batcher_never_asks_to_flush() -> None:
    batcher = Batcher()
    assert batcher.is_empty
    assert not batcher.should_flush(at(1000), max_rows=1, max_seconds=0.0)


def test_it_flushes_when_the_row_threshold_is_reached() -> None:
    batcher = Batcher()
    for offset in range(3):
        batcher.add_row("circuits", "vane.f1.circuits", 0, row(offset), T0)
    assert not batcher.should_flush(T0, max_rows=4, max_seconds=60)
    assert batcher.should_flush(T0, max_rows=3, max_seconds=60)


def test_quarantined_messages_count_towards_the_row_threshold() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), T0)
    batcher.add_dead(dead(1), T0)
    assert batcher.size == 2
    assert batcher.should_flush(T0, max_rows=2, max_seconds=60)


def test_it_flushes_when_the_oldest_item_is_old_enough() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(10))
    assert not batcher.should_flush(at(11.9), max_rows=100, max_seconds=2.0)
    assert batcher.should_flush(at(12.0), max_rows=100, max_seconds=2.0)


def test_age_is_measured_from_the_oldest_item_not_the_newest() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(0))
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(1), at(1.9))
    assert batcher.should_flush(at(2.0), max_rows=100, max_seconds=2.0)


def test_a_quarantined_message_alone_can_trigger_the_age_flush() -> None:
    batcher = Batcher()
    batcher.add_dead(dead(0), at(0))
    assert batcher.should_flush(at(2.0), max_rows=100, max_seconds=2.0)


def test_rows_are_grouped_per_stream_and_partition_in_offset_order() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(4), at(1))
    batcher.add_row("drivers", "vane.f1.drivers", 0, row(5), at(2))
    batcher.add_row("circuits", "vane.f1.circuits", 1, row(2), at(3))
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(6), at(4))
    batches = batcher.batches()
    assert [(b.stream, b.partition, [r.offset for r in b.rows]) for b in batches] == [
        ("circuits", 0, [4, 6]),
        ("drivers", 0, [5]),
        ("circuits", 1, [2]),
    ]


def test_a_batch_is_dated_by_its_first_row() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(5))
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(1), at(9))
    assert batcher.batches()[0].created_at == at(5)


def test_batches_are_stable_between_calls() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(5))
    assert batcher.batches() == batcher.batches()


def test_dead_letters_are_grouped_per_partition() -> None:
    batcher = Batcher()
    batcher.add_dead(dead(3, partition=1), at(1))
    batcher.add_dead(dead(4, partition=0), at(2))
    batcher.add_dead(dead(5, partition=1), at(3))
    groups = batcher.dead_letters()
    assert [(g.partition, [r.offset for r in g.records]) for g in groups] == [
        (1, [3, 5]),
        (0, [4]),
    ]


def test_discarding_a_batch_removes_only_that_batch() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), T0)
    batcher.add_row("drivers", "vane.f1.drivers", 0, row(1), T0)
    first, second = batcher.batches()
    batcher.discard_batch(first)
    assert batcher.batches() == [second]
    assert batcher.size == 1


def test_discarding_dead_letters_removes_them() -> None:
    batcher = Batcher()
    batcher.add_dead(dead(0), T0)
    batcher.discard_dead(batcher.dead_letters()[0])
    assert batcher.is_empty


def test_after_a_discard_age_follows_the_remaining_items() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(0))
    batcher.add_row("drivers", "vane.f1.drivers", 0, row(1), at(5))
    batcher.discard_batch(batcher.batches()[0])
    assert not batcher.should_flush(at(6), max_rows=100, max_seconds=2.0)
    assert batcher.should_flush(at(7), max_rows=100, max_seconds=2.0)


def test_rows_added_after_a_discard_start_a_new_batch() -> None:
    batcher = Batcher()
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(0), at(0))
    batcher.discard_batch(batcher.batches()[0])
    batcher.add_row("circuits", "vane.f1.circuits", 0, row(1), at(9))
    batch = batcher.batches()[0]
    assert (batch.created_at, batch.first_offset) == (at(9), 1)
