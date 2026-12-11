import pytest

from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_models.ports.anomaly import AnomalyDetector


def _series(*values: float) -> list[list[float]]:
    return [[v] for v in values]


def test_conforms_and_returns_one_score_per_row() -> None:
    detector = RobustZScoreDetector()
    assert isinstance(detector, AnomalyDetector)
    scores = detector.score(_series(1, 2, 3, 4, 5))
    assert [s.index for s in scores] == [0, 1, 2, 3, 4]


def test_flags_the_obvious_outlier_only() -> None:
    scores = RobustZScoreDetector().score(_series(10, 11, 9, 10, 10.5, 9.5, 100))
    assert [s.is_anomaly for s in scores] == [False] * 6 + [True]
    assert scores[-1].score > max(s.score for s in scores[:-1])


def test_score_is_symmetric_for_low_outliers() -> None:
    scores = RobustZScoreDetector().score(_series(10, 11, 9, 10, 10.5, 9.5, -80))
    assert scores[-1].is_anomaly


def test_threshold_is_configurable() -> None:
    values = _series(10, 11, 9, 10, 10.5, 9.5, 14)
    assert not RobustZScoreDetector(threshold=50.0).score(values)[-1].is_anomaly
    assert RobustZScoreDetector(threshold=1.0).score(values)[-1].is_anomaly


def test_mad_zero_falls_back_to_mean_absolute_deviation() -> None:
    scores = RobustZScoreDetector().score(_series(5, 5, 5, 5, 5, 5, 5, 9))
    assert [s.is_anomaly for s in scores] == [False] * 7 + [True]


def test_constant_series_has_no_anomalies() -> None:
    scores = RobustZScoreDetector().score(_series(3, 3, 3, 3))
    assert all(s.score == 0.0 and not s.is_anomaly for s in scores)


def test_short_series_is_never_anomalous() -> None:
    scores = RobustZScoreDetector(min_points=5).score(_series(1, 1000, 1, 1))
    assert all(s.score == 0.0 and not s.is_anomaly for s in scores)


def test_multivariate_rows_use_the_largest_column_score() -> None:
    rows = [[1.0, 50.0], [1.1, 51.0], [0.9, 49.0], [1.0, 50.5], [1.05, 49.5], [1.0, 500.0]]
    scores = RobustZScoreDetector().score(rows)
    assert [s.is_anomaly for s in scores] == [False] * 5 + [True]


def test_empty_input_gives_empty_output() -> None:
    assert RobustZScoreDetector().score([]) == []


def test_results_are_deterministic() -> None:
    values = _series(1, 2, 3, 40, 5, 6)
    assert RobustZScoreDetector().score(values) == RobustZScoreDetector().score(values)


@pytest.mark.parametrize(
    "rows",
    [[[1.0], [1.0, 2.0]], [[float("nan")], [1.0], [2.0]], [[]]],
)
def test_rejects_ragged_or_non_finite_rows(rows: list[list[float]]) -> None:
    with pytest.raises(ValueError, match="rows"):
        RobustZScoreDetector().score(rows)


@pytest.mark.parametrize("kwargs", [{"threshold": 0.0}, {"min_points": 0}])
def test_rejects_bad_parameters(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        RobustZScoreDetector(**kwargs)  # type: ignore[arg-type]
