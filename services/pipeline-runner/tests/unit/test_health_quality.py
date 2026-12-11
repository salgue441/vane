"""The quality scores in the health record."""

from datetime import UTC, datetime

from vane_runner.domain.anomaly import DlqBucket, DlqRate, LapAnomalies, SessionAnomalies
from vane_runner.domain.health import (
    Attempt,
    AttemptStatus,
    Quality,
    health_from_json,
    health_to_json,
    next_health,
)

T1 = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
RATE = DlqRate(60, 3.5, (DlqBucket(T1, 0, 0.0, False), DlqBucket(T1, 9, 12.5, True)))
LAPS = LapAnomalies(0.1, (SessionAnomalies("s1", 2024, 5, "R", 100, 7, 0.07, -0.1, 0.12, 0.3),))


def attempt(status: AttemptStatus) -> Attempt:
    return Attempt("r", status, T1, None if status is AttemptStatus.SUCCESS else "boom")


def test_the_document_carries_the_series_and_the_raw_scores() -> None:
    health = next_health(None, attempt(AttemptStatus.SUCCESS), {}, {}, Quality(RATE, LAPS))

    document = health_to_json(health)

    assert document["dlq_rate"] == {
        "bucket_seconds": 60,
        "zscore_threshold": 3.5,
        "max_zscore": 12.5,
        "spike": True,
        "series": [
            {"start": "2026-12-10T10:00:00Z", "count": 0, "zscore": 0.0, "is_spike": False},
            {"start": "2026-12-10T10:00:00Z", "count": 9, "zscore": 12.5, "is_spike": True},
        ],
    }
    assert document["lap_anomalies"] == {
        "score_threshold": 0.1,
        "sessions": [
            {
                "session_id": "s1",
                "season_year": 2024,
                "round_number": 5,
                "session_type": "R",
                "laps": 100,
                "anomalous_laps": 7,
                "anomalous_share": 0.07,
                "score_p50": -0.1,
                "score_p95": 0.12,
                "score_max": 0.3,
            }
        ],
    }


def test_the_scores_survive_a_round_trip() -> None:
    health = next_health(None, attempt(AttemptStatus.SUCCESS), {}, {}, Quality(RATE, LAPS))

    assert health_from_json(health_to_json(health)) == health


def test_a_record_without_scores_reads_and_writes_nulls() -> None:
    document = health_to_json(next_health(None, attempt(AttemptStatus.SUCCESS), {}, {}))
    assert (document["dlq_rate"], document["lap_anomalies"]) == (None, None)
    del document["dlq_rate"], document["lap_anomalies"]

    assert health_from_json(document).quality == Quality()


def test_a_failed_attempt_keeps_the_lap_scores_of_the_published_snapshot() -> None:
    previous = next_health(None, attempt(AttemptStatus.SUCCESS), {}, {}, Quality(RATE, LAPS))
    newer = DlqRate(60, 3.5, ())

    health = next_health(previous, attempt(AttemptStatus.FAILED), None, {}, Quality(newer))

    assert health.quality == Quality(newer, LAPS)


def test_scores_that_could_not_be_computed_keep_their_previous_value() -> None:
    previous = next_health(None, attempt(AttemptStatus.SUCCESS), {}, {}, Quality(RATE, LAPS))

    health = next_health(previous, attempt(AttemptStatus.SUCCESS), {}, {})

    assert health.quality == Quality(RATE, LAPS)
