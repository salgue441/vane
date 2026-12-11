import pytest

from vane_models.domain.anomaly import AnomalyScore
from vane_models.domain.classification import Classification
from vane_models.domain.embedding import Embedding


def test_classification_holds_scores() -> None:
    result = Classification("a", 0.75, {"a": 0.75, "b": 0.25})
    assert result.label == "a"
    assert result.scores["b"] == 0.25


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_classification_rejects_out_of_range_confidence(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence"):
        Classification("a", confidence, {"a": confidence})


def test_anomaly_score_fields() -> None:
    score = AnomalyScore(index=2, score=3.5, is_anomaly=True)
    assert (score.index, score.score, score.is_anomaly) == (2, 3.5, True)


def test_embedding_is_a_tuple_of_floats() -> None:
    vector: Embedding = (0.1, 0.2)
    assert len(vector) == 2
