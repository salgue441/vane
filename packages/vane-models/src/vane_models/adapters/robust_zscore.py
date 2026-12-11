"""Anomaly detector based on robust (median/MAD) z-scores."""

import math
from collections.abc import Sequence

from vane_models.domain.anomaly import AnomalyScore
from vane_models.domain.robust_stats import robust_scores

DEFAULT_THRESHOLD = 3.5
DEFAULT_MIN_POINTS = 3


class RobustZScoreDetector:
    """``AnomalyDetector`` scoring each row by its largest per-column robust z-score.

    Series shorter than ``min_points`` rows cannot be scored reliably, so every
    row gets score 0.0 and is not flagged.
    """

    def __init__(
        self, *, threshold: float = DEFAULT_THRESHOLD, min_points: int = DEFAULT_MIN_POINTS
    ) -> None:
        """Create the detector.

        Args:
            threshold: A row is anomalous when its score exceeds this value.
            min_points: Fewest rows needed to score anything.

        Raises:
            ValueError: A parameter is not positive.

        """
        if threshold <= 0 or min_points <= 0:
            raise ValueError("threshold and min_points must be positive")
        self._threshold = threshold
        self._min_points = min_points

    def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
        """Score each row.

        Raises:
            ValueError: Rows are empty, ragged or contain non-finite numbers.

        """
        _validate(values)
        if len(values) < self._min_points:
            return [AnomalyScore(i, 0.0, False) for i in range(len(values))]
        columns = [robust_scores([row[j] for row in values]) for j in range(len(values[0]))]
        scores = [max(column[i] for column in columns) for i in range(len(values))]
        return [AnomalyScore(i, s, s > self._threshold) for i, s in enumerate(scores)]


def _validate(values: Sequence[Sequence[float]]) -> None:
    if not values:
        return
    width = len(values[0])
    if width == 0 or any(len(row) != width for row in values):
        raise ValueError("rows must be non-empty and of equal length")
    if not all(math.isfinite(x) for row in values for x in row):
        raise ValueError("rows must contain only finite numbers")
