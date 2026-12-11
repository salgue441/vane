"""Port: the two classical models that screen a question."""

from typing import Protocol

from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder


class Classifiers(Protocol):
    """Hands out classifiers that work on a given embedder's vectors."""

    def injection(self, embedder: Embedder) -> TextClassifier:
        """Labels ``injection`` or ``benign``."""
        ...

    def answerability(self, embedder: Embedder) -> TextClassifier:
        """Labels ``answerable``, ``ambiguous`` or ``unanswerable``."""
        ...
