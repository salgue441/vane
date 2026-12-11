"""Anomaly detector backed by scikit-learn's Isolation Forest."""

from collections.abc import Sequence

import numpy as np
from sklearn.ensemble import IsolationForest

from vane_models.domain.anomaly import AnomalyScore
from vane_models.domain.linear import Array


class IsolationForestDetector:
    """``AnomalyDetector`` over an Isolation Forest with a fixed seed.

    The score is the negated ``decision_function``: larger is more anomalous and
    a positive score means the forest labels the row an outlier. ``score`` on a
    detector that was never fitted fits on the rows it is given, which is the
    usual unsupervised use (for example, the laps of one session).
    """

    def __init__(
        self,
        *,
        random_state: int,
        n_estimators: int = 100,
        contamination: float | str = "auto",
    ) -> None:
        """Create the detector.

        Args:
            random_state: Seed; the same seed and data give identical scores.
            n_estimators: Number of trees.
            contamination: Expected share of outliers in (0, 0.5], or ``"auto"``.

        """
        self._forest = IsolationForest(
            n_estimators=n_estimators, contamination=contamination, random_state=random_state
        )
        self._fitted = False

    def fit(self, values: Sequence[Sequence[float]]) -> None:
        """Fit the forest on ``values``.

        Raises:
            ValueError: ``values`` is empty or ragged.

        """
        matrix = _matrix(values)
        if matrix.shape[0] == 0:
            raise ValueError("fit needs at least one row")
        self._forest.fit(matrix)
        self._fitted = True

    def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
        """Score each row, fitting on ``values`` first if nothing was fitted yet."""
        matrix = _matrix(values)
        if matrix.shape[0] == 0:
            return []
        if not self._fitted:
            if matrix.shape[0] < _MIN_FIT_ROWS:
                return [AnomalyScore(0, 0.0, False)]
            self.fit(values)
        scores = -self._forest.decision_function(matrix)
        flags = self._forest.predict(matrix) == -1
        return [
            AnomalyScore(i, float(s), bool(f))
            for i, (s, f) in enumerate(zip(scores, flags, strict=True))
        ]


_MIN_FIT_ROWS = 2


def _matrix(values: Sequence[Sequence[float]]) -> Array:
    if len(values) == 0:
        return np.empty((0, 0))
    if len({len(row) for row in values}) != 1:
        raise ValueError("rows must have equal length")
    return np.array(values, dtype=np.float64)
