from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_models.domain.anomaly import AnomalyScore
from vane_runner.domain.anomaly import SessionLaps, score_dlq_rate, score_laps
from vane_runner.domain.settings import AnomalySettings

NOW = datetime(2026, 12, 10, 12, 0, 30, tzinfo=UTC)
SETTINGS = AnomalySettings(dlq_bucket_seconds=60, dlq_window_buckets=10)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


def session(laps: Sequence[tuple[float, float]], name: str = "s1") -> SessionLaps:
    return SessionLaps(name, 2024, 5, "R", tuple(laps))


def test_the_series_has_one_bucket_per_interval_including_the_quiet_ones() -> None:
    rate = score_dlq_rate([ago(0), ago(0), ago(3)], NOW, SETTINGS, RobustZScoreDetector())

    assert [b.count for b in rate.buckets] == [0, 0, 0, 0, 0, 0, 1, 0, 0, 2]
    assert rate.buckets[-1].start == datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    assert rate.bucket_seconds == 60


def test_records_outside_the_window_are_left_out() -> None:
    rate = score_dlq_rate([ago(60), ago(-5)], NOW, SETTINGS, RobustZScoreDetector())

    assert sum(b.count for b in rate.buckets) == 0
    assert rate.max_zscore == 0.0
    assert not rate.spike


def test_a_burst_is_a_spike_and_keeps_its_raw_score() -> None:
    steady = [ago(m) for m in range(1, 10) for _ in range(2)]
    burst = [ago(0)] * 80

    rate = score_dlq_rate(steady + burst, NOW, SETTINGS, RobustZScoreDetector())

    assert rate.spike
    assert rate.buckets[-1].is_spike
    assert rate.max_zscore == rate.buckets[-1].zscore > SETTINGS.dlq_zscore_threshold
    assert not any(b.is_spike for b in rate.buckets[:-1])


def test_a_lull_is_unusual_but_not_a_spike() -> None:
    steady = [ago(m) for m in range(1, 10) for _ in range(50)]

    rate = score_dlq_rate(steady, NOW, SETTINGS, RobustZScoreDetector())

    assert rate.buckets[-1].count == 0
    assert rate.buckets[-1].zscore > 0
    assert not rate.spike


def test_the_threshold_comes_from_the_settings() -> None:
    times = [ago(m) for m in range(10)] + [ago(0)] * 3
    lax = SETTINGS.model_copy(update={"dlq_zscore_threshold": 1e9})

    assert not score_dlq_rate(times, NOW, lax, RobustZScoreDetector()).spike


def test_odd_laps_of_a_session_are_the_anomalous_share() -> None:
    normal = [(1.0 + i % 5 * 0.001, 1.0 + i % 3 * 0.001) for i in range(95)]
    slow = [(1.4, 1.4), (1.5, 1.5), (1.45, 1.45), (1.6, 1.6), (1.55, 1.55)]

    [scored] = score_laps(
        [session(normal + slow)], 0.1, lambda: IsolationForestDetector(random_state=0)
    ).sessions

    assert (scored.laps, scored.session_id, scored.season_year) == (100, "s1", 2024)
    assert 5 <= scored.anomalous_laps <= 10
    assert scored.anomalous_share == scored.anomalous_laps / 100
    assert scored.score_p50 < scored.score_p95 <= scored.score_max


def test_each_session_is_judged_on_its_own_laps() -> None:
    fitted: list[int] = []

    class Recording:
        def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
            fitted.append(len(values))
            return [AnomalyScore(i, 0.5 if i == 0 else -0.5, False) for i in range(len(values))]

    result = score_laps(
        [session([(1.0, 1.0)] * 30, "a"), session([(1.0, 1.0)] * 40, "b")], 0.0, Recording
    )

    assert fitted == [30, 40]
    assert [s.anomalous_laps for s in result.sessions] == [1, 1]
    assert result.score_threshold == 0.0


def test_a_session_with_too_few_laps_is_not_scored() -> None:
    result = score_laps(
        [session([(1.0, 1.0)] * 5)], 0.1, lambda: IsolationForestDetector(random_state=0)
    )

    assert result.sessions == ()
