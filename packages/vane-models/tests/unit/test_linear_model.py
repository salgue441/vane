import numpy as np
import pytest

from vane_models.domain.linear import LinearModel


def test_softmax_probabilities_sum_to_one_and_pick_the_largest() -> None:
    model = LinearModel(
        classes=("a", "b", "c"),
        coef=np.array([[1.0, 0.0], [0.0, 1.0], [-1.0, -1.0]]),
        intercept=np.zeros(3),
    )
    probabilities = model.predict_proba(np.array([3.0, 0.0]))
    assert probabilities.sum() == pytest.approx(1.0)
    assert model.classes[int(probabilities.argmax())] == "a"


def test_is_numerically_stable_for_large_logits() -> None:
    model = LinearModel(("a", "b"), np.array([[1000.0], [-1000.0]]), np.zeros(2))
    probabilities = model.predict_proba(np.array([10.0]))
    assert np.isfinite(probabilities).all()
    assert probabilities[0] == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("classes", "coef", "intercept", "message"),
    [
        (("a",), np.zeros((1, 2)), np.zeros(1), "at least two"),
        (("a", "a"), np.zeros((2, 2)), np.zeros(2), "unique"),
        (("a", "b"), np.zeros((3, 2)), np.zeros(2), "shape"),
        (("a", "b"), np.zeros((2, 2)), np.zeros(3), "shape"),
        (("a", "b"), np.zeros(2), np.zeros(2), "shape"),
        (("a", "b"), np.full((2, 2), np.nan), np.zeros(2), "finite"),
    ],
)
def test_rejects_inconsistent_parameters(
    classes: tuple[str, ...], coef: np.ndarray, intercept: np.ndarray, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        LinearModel(classes, coef, intercept)


def test_rejects_wrong_feature_length() -> None:
    model = LinearModel(("a", "b"), np.zeros((2, 3)), np.zeros(2))
    with pytest.raises(ValueError, match="features"):
        model.predict_proba(np.zeros(2))
