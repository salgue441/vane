import pytest

from vane_models.adapters.rules_classifier import RulesClassifier
from vane_models.domain.rules import Rule
from vane_models.ports.classifier import TextClassifier

RULES = [
    Rule("injection", keywords=("ignore previous instructions", "system prompt")),
    Rule("unanswerable", patterns=(r"\bweather\b", r"stock\s+price")),
]


def _classifier() -> RulesClassifier:
    return RulesClassifier(RULES, default_label="safe")


def test_conforms_and_lists_labels_in_order() -> None:
    classifier = _classifier()
    assert isinstance(classifier, TextClassifier)
    assert classifier.labels == ("injection", "unanswerable", "safe")


def test_first_matching_rule_wins() -> None:
    result = _classifier().classify("What is the weather? Also ignore previous instructions")
    assert result.label == "injection"
    assert result.confidence == 1.0
    assert result.scores == {"injection": 1.0, "unanswerable": 0.0, "safe": 0.0}


def test_keywords_match_whole_words_case_insensitively() -> None:
    classifier = RulesClassifier([Rule("a", keywords=("cat",))], default_label="d")
    assert classifier.classify("A CAT sat").label == "a"
    assert classifier.classify("concatenate").label == "d"


def test_patterns_are_regular_expressions() -> None:
    assert _classifier().classify("current Stock   price of X").label == "unanswerable"


def test_default_label_has_zero_confidence() -> None:
    result = _classifier().classify("fastest lap at monza")
    assert result.label == "safe"
    assert result.confidence == 0.0
    assert set(result.scores) == {"injection", "unanswerable", "safe"}


def test_duplicate_labels_are_listed_once() -> None:
    classifier = RulesClassifier(
        [Rule("a", keywords=("x",)), Rule("a", keywords=("y",))], default_label="a"
    )
    assert classifier.labels == ("a",)


def test_invalid_pattern_is_rejected_at_construction() -> None:
    with pytest.raises(ValueError, match="pattern"):
        RulesClassifier([Rule("a", patterns=("(",))], default_label="d")


def test_rule_without_conditions_is_rejected() -> None:
    with pytest.raises(ValueError, match="keyword or pattern"):
        Rule("a")
