from datetime import UTC, datetime

import pytest

from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.envelope import Op

NOW = datetime(2026, 12, 10, 23, 59, tzinfo=UTC)


def row(offset: int) -> BronzeRow:
    return BronzeRow(
        offset=offset,
        op=Op.CREATE,
        lsn=1,
        source_ts_ms=2,
        contract_version=1,
        ingested_at=NOW,
        values={"id": "x"},
    )


def test_a_batch_spans_the_offsets_of_its_rows() -> None:
    batch = BronzeBatch("circuits", "vane.f1.circuits", 3, NOW, (row(7), row(9), row(12)))
    assert (batch.first_offset, batch.last_offset) == (7, 12)


def test_a_batch_knows_its_partition_position() -> None:
    batch = BronzeBatch("circuits", "vane.f1.circuits", 3, NOW, (row(7),))
    assert (batch.position.topic, batch.position.partition) == ("vane.f1.circuits", 3)


def test_a_batch_without_rows_is_rejected() -> None:
    with pytest.raises(ValueError, match="at least one row"):
        BronzeBatch("circuits", "vane.f1.circuits", 0, NOW, ())
