"""A cycle scores data quality without ever letting a score stop a publish."""

from datetime import UTC, datetime

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_runner.domain.anomaly import SessionLaps
from vane_runner.domain.build import BuildResult
from vane_runner.domain.cycle import CyclePorts, Scoring, run_cycle
from vane_runner.domain.errors import PublishError
from vane_runner.domain.health import AttemptStatus, Health
from vane_runner.domain.settings import AnomalySettings
from vane_runner.testing import (
    FakeClock,
    FakeLapFeatures,
    FixedDlq,
    MemoryHealthStore,
    RecordingPublisher,
    ScriptedTransformer,
    SequenceRunIds,
)

NOW = datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
LAPS = [SessionLaps("s1", 2024, 5, "R", tuple((1.0 + i * 0.001, 1.0) for i in range(30)))]


def cycle(  # noqa: PLR0913 - one argument per collaborator a test replaces
    outcome: BuildResult,
    *,
    dlq: FixedDlq | None = None,
    features: FakeLapFeatures | None = None,
    publisher: RecordingPublisher | None = None,
    health: MemoryHealthStore | None = None,
    anomaly: AnomalySettings | None = None,
) -> Health:
    health = health or MemoryHealthStore()
    ports = CyclePorts(
        ScriptedTransformer(outcome),
        publisher or RecordingPublisher(),
        health,
        dlq or FixedDlq({"null_reference": 2}, times=[NOW, NOW]),
        FakeClock(NOW),
        SequenceRunIds(),
        Scoring(
            features or FakeLapFeatures(LAPS),
            RobustZScoreDetector(),
            lambda: IsolationForestDetector(random_state=0),
        ),
    )
    run_cycle(ports, keep_snapshots=5, anomaly=anomaly or AnomalySettings())
    return health.writes[-1]


def test_a_green_cycle_records_both_scores() -> None:
    health = cycle(BuildResult(success=True))

    assert health.quality.dlq_rate is not None
    assert health.quality.dlq_rate.buckets[-1].count == 2
    assert health.quality.lap_anomalies is not None
    assert [s.session_id for s in health.quality.lap_anomalies.sessions] == ["s1"]


def test_the_settings_of_the_cycle_decide_windows_and_thresholds() -> None:
    features = FakeLapFeatures(LAPS)
    settings = AnomalySettings(dlq_window_buckets=5, lap_score_threshold=0.25, lap_sessions=3)

    health = cycle(BuildResult(success=True), features=features, anomaly=settings)

    assert features.limits == [3]
    assert health.quality.dlq_rate is not None
    assert len(health.quality.dlq_rate.buckets) == 5
    assert health.quality.lap_anomalies is not None
    assert health.quality.lap_anomalies.score_threshold == 0.25


def test_a_failed_build_scores_the_dead_letters_but_not_the_laps() -> None:
    features = FakeLapFeatures(LAPS)

    health = cycle(BuildResult(success=False, error="x"), features=features)

    assert health.last_attempt.status is AttemptStatus.FAILED
    assert health.quality.dlq_rate is not None
    assert health.quality.lap_anomalies is None
    assert features.limits == []


def test_a_failed_publish_does_not_replace_the_lap_scores() -> None:
    publisher = RecordingPublisher()
    publisher.publish_error = PublishError("disk full")

    health = cycle(BuildResult(success=True), publisher=publisher)

    assert health.quality.lap_anomalies is None


def test_a_scorer_that_breaks_does_not_stop_the_publish() -> None:
    publisher = RecordingPublisher()
    features = FakeLapFeatures(error=RuntimeError("boom"))

    health = cycle(
        BuildResult(success=True),
        features=features,
        publisher=publisher,
        dlq=FixedDlq(times_error=RuntimeError("no store")),
    )

    assert health.last_attempt.status is AttemptStatus.SUCCESS
    assert publisher.published
    assert health.quality.lap_anomalies is None
    assert health.quality.dlq_rate is None


def test_features_are_passed_through_in_order() -> None:
    features = [*LAPS, SessionLaps("s2", 2024, 4, "SR", LAPS[0].features)]

    health = cycle(BuildResult(success=True), features=FakeLapFeatures(features))

    assert health.quality.lap_anomalies is not None
    assert [s.session_id for s in health.quality.lap_anomalies.sessions] == ["s1", "s2"]
