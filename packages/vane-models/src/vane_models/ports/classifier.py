"""Text classifier port."""

from typing import Protocol, runtime_checkable

from vane_models.domain.classification import Classification


@runtime_checkable
class TextClassifier(Protocol):
    """Text in, label and confidence out."""

    @property
    def labels(self) -> tuple[str, ...]:
        """Every label the classifier can return."""
        ...

    def classify(self, text: str) -> Classification:
        """Classify one text; the label is always one of ``labels``."""
        ...
