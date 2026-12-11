from datetime import UTC, datetime

import pytest

from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord

NOW = datetime(2026, 12, 10, tzinfo=UTC)


def record(offset: int) -> DlqRecord:
    return DlqRecord("circuits", None, "not_json", "d", "x", "vane.f1.circuits", 2, offset, NOW)


def test_a_dead_letter_batch_spans_its_offsets() -> None:
    batch = DeadLetterBatch("vane.f1.circuits", 2, NOW, (record(4), record(8)))
    assert (batch.first_offset, batch.last_offset) == (4, 8)


def test_a_dead_letter_batch_knows_its_partition_position() -> None:
    batch = DeadLetterBatch("vane.f1.circuits", 2, NOW, (record(4),))
    assert (batch.position.topic, batch.position.partition) == ("vane.f1.circuits", 2)


def test_an_empty_dead_letter_batch_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one record"):
        DeadLetterBatch("vane.f1.circuits", 2, NOW, ())
