"""A multinomial logistic model evaluated with numpy, independent of scikit-learn."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

type Array = NDArray[np.float64]

_MIN_CLASSES = 2
_MATRIX_NDIM = 2


@dataclass(frozen=True, slots=True)
class LinearModel:
    """Softmax over ``coef @ x + intercept``.

    A binary logistic regression is represented with two symmetric rows, so one
    code path serves every class count.

    Attributes:
        classes: Class labels, one per coefficient row.
        coef: Matrix of shape (classes, features).
        intercept: Vector of length classes.

    """

    classes: tuple[str, ...]
    coef: Array
    intercept: Array

    def __post_init__(self) -> None:
        """Validate shapes and values."""
        if len(self.classes) < _MIN_CLASSES:
            raise ValueError("a model needs at least two classes")
        if len(set(self.classes)) != len(self.classes):
            raise ValueError("class labels must be unique")
        rows = len(self.classes)
        if (
            self.coef.ndim != _MATRIX_NDIM
            or self.coef.shape[0] != rows
            or self.intercept.shape != (rows,)
        ):
            raise ValueError("coefficient or intercept shape does not match the classes")
        if not (np.isfinite(self.coef).all() and np.isfinite(self.intercept).all()):
            raise ValueError("parameters must be finite")

    @property
    def features(self) -> int:
        """Length of the input vectors."""
        return int(self.coef.shape[1])

    def predict_proba(self, x: Array) -> Array:
        """Class probabilities for one feature vector, aligned with ``classes``."""
        if x.shape != (self.features,):
            raise ValueError(f"expected {self.features} features, got shape {x.shape}")
        logits = self.coef @ x + self.intercept
        exp = np.exp(logits - logits.max())
        return np.asarray(exp / exp.sum(), dtype=np.float64)
