"""What the runner writes to health.json is what other services read from it."""

import json
from datetime import UTC, datetime
from pathlib import Path

from vane_runner.domain.anomaly import DlqBucket, DlqRate, LapAnomalies
from vane_runner.domain.health import Attempt, AttemptStatus, Health, Quality, health_to_json
from vane_snapshots import read_health

MOMENT = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)


def test_a_record_with_scores_is_readable(tmp_path: Path) -> None:
    rate = DlqRate(60, 3.5, (DlqBucket(MOMENT, 0, 0.0, False), DlqBucket(MOMENT, 9, 7.5, True)))
    written = Health(
        Attempt("r", AttemptStatus.SUCCESS, MOMENT, None),
        None,
        {},
        {"schema": 9},
        Quality(rate, LapAnomalies(0.1, ())),
    )
    (tmp_path / "health.json").write_text(json.dumps(health_to_json(written)), encoding="utf-8")

    read = read_health(tmp_path)

    assert read is not None
    assert read.dlq_rate is not None
    assert (read.dlq_rate.max_zscore, read.dlq_rate.spike) == (7.5, True)
