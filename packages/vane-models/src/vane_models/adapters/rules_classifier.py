"""Rule-based text classifier: no model, no training."""

from collections.abc import Sequence

from vane_models.domain.classification import Classification
from vane_models.domain.rules import Rule


class RulesClassifier:
    """``TextClassifier`` that applies ordered rules and falls back to a default.

    A match has confidence 1.0. Text that matches no rule gets the default label
    with confidence 0.0 and all scores zero, so callers can tell "no evidence"
    from "matched".
    """

    def __init__(self, rules: Sequence[Rule], *, default_label: str) -> None:
        """Create the classifier.

        Args:
            rules: Rules in priority order; the first match wins.
            default_label: Label returned when no rule matches.

        """
        self._rules = tuple(rules)
        self._default = default_label
        ordered = [rule.label for rule in self._rules] + [default_label]
        self._labels = tuple(dict.fromkeys(ordered))

    @property
    def labels(self) -> tuple[str, ...]:
        """Rule labels in priority order, then the default label."""
        return self._labels

    def classify(self, text: str) -> Classification:
        """Return the label of the first matching rule, or the default."""
        for rule in self._rules:
            if rule.matches(text):
                return self._result(rule.label, 1.0)
        return self._result(self._default, 0.0)

    def _result(self, label: str, confidence: float) -> Classification:
        scores = {name: (confidence if name == label else 0.0) for name in self._labels}
        return Classification(label, confidence, scores)
