"""Every AnomalyDetector implementation must pass this suite (substitutability)."""

from collections.abc import Callable

import pytest

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_models.ports.anomaly import AnomalyDetector

NORMAL = [10.0, 10.4, 9.7, 10.1, 9.9, 10.3, 9.8, 10.2, 10.0, 9.6, 10.5, 9.9] * 3
SERIES = [[v] for v in [*NORMAL, 60.0]]
ROWS = [[v, v * 2.0 + 1.0] for v in [*NORMAL, 10.0]] + [[10.0, 90.0]]


@pytest.fixture(params=["robust_zscore", "isolation_forest"])
def make(request: pytest.FixtureRequest) -> Callable[[], AnomalyDetector]:
    factories: dict[str, Callable[[], AnomalyDetector]] = {
        "robust_zscore": RobustZScoreDetector,
        "isolation_forest": lambda: IsolationForestDetector(random_state=0, contamination=0.05),
    }
    return factories[request.param]


def test_is_an_anomaly_detector(make: Callable[[], AnomalyDetector]) -> None:
    assert isinstance(make(), AnomalyDetector)


def test_one_score_per_row_in_order(make: Callable[[], AnomalyDetector]) -> None:
    scores = make().score(SERIES)
    assert [s.index for s in scores] == list(range(len(SERIES)))


def test_flags_the_obvious_outlier_and_scores_it_highest(
    make: Callable[[], AnomalyDetector],
) -> None:
    scores = make().score(SERIES)
    assert scores[-1].is_anomaly
    assert scores[-1].score == max(s.score for s in scores)


def test_most_normal_points_are_not_flagged(make: Callable[[], AnomalyDetector]) -> None:
    scores = make().score(SERIES)
    assert sum(s.is_anomaly for s in scores[:-1]) <= 3


def test_works_on_multivariate_rows(make: Callable[[], AnomalyDetector]) -> None:
    scores = make().score(ROWS)
    assert len(scores) == len(ROWS)
    assert scores[-1].is_anomaly


def test_empty_input_gives_empty_output(make: Callable[[], AnomalyDetector]) -> None:
    assert make().score([]) == []


def test_scoring_is_reproducible_across_instances(make: Callable[[], AnomalyDetector]) -> None:
    assert make().score(SERIES) == make().score(SERIES)
