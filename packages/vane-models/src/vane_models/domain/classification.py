"""Value type of the classifier port."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Classification:
    """A predicted label with its confidence.

    Attributes:
        label: The predicted label.
        confidence: Confidence in [0, 1]; the largest entry of ``scores``.
        scores: Score per known label.

    """

    label: str
    confidence: float
    scores: Mapping[str, float]

    def __post_init__(self) -> None:
        """Reject a confidence outside [0, 1]."""
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must lie in [0, 1]")
