"""Anomaly detector port."""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from vane_models.domain.anomaly import AnomalyScore


@runtime_checkable
class AnomalyDetector(Protocol):
    """Feature rows in, one anomaly score per row out."""

    def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
        """Score each row; a univariate series is rows of length one.

        Empty input gives empty output.
        """
        ...
