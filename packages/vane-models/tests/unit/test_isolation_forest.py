import numpy as np
import pytest

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.ports.anomaly import AnomalyDetector


def _data() -> list[list[float]]:
    rng = np.random.default_rng(3)
    normal = rng.normal(loc=[10.0, 50.0], scale=0.5, size=(60, 2)).tolist()
    return [*normal, [30.0, 5.0]]


def test_conforms_and_scores_every_row() -> None:
    detector = IsolationForestDetector(random_state=1)
    assert isinstance(detector, AnomalyDetector)
    assert [s.index for s in detector.score(_data())] == list(range(61))


def test_flags_the_outlier_when_scoring_unfitted() -> None:
    scores = IsolationForestDetector(random_state=1, contamination=0.05).score(_data())
    assert scores[-1].is_anomaly
    assert scores[-1].score == max(s.score for s in scores)
    assert sum(s.is_anomaly for s in scores) <= 5


def test_fit_then_score_new_rows() -> None:
    detector = IsolationForestDetector(random_state=1)
    detector.fit(_data()[:60])
    scores = detector.score([[10.0, 50.0], [30.0, 5.0]])
    assert [s.is_anomaly for s in scores] == [False, True]


def test_same_seed_gives_identical_scores() -> None:
    first = IsolationForestDetector(random_state=5).score(_data())
    second = IsolationForestDetector(random_state=5).score(_data())
    assert first == second


def test_empty_input_gives_empty_output() -> None:
    assert IsolationForestDetector(random_state=1).score([]) == []


def test_single_row_is_not_anomalous() -> None:
    (score,) = IsolationForestDetector(random_state=1).score([[1.0, 2.0]])
    assert (score.score, score.is_anomaly) == (0.0, False)


def test_fit_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="fit"):
        IsolationForestDetector(random_state=1).fit([])


def test_rejects_ragged_rows() -> None:
    with pytest.raises(ValueError, match="rows"):
        IsolationForestDetector(random_state=1).score([[1.0], [1.0, 2.0]])
