"""Value type of the anomaly detector port."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AnomalyScore:
    """The anomaly verdict for one input row.

    Attributes:
        index: Position of the row in the input.
        score: Larger means more anomalous.
        is_anomaly: Whether the score crossed the detector's threshold.

    """

    index: int
    score: float
    is_anomaly: bool
