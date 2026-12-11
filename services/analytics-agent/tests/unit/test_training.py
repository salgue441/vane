from collections import Counter
from pathlib import Path

import pytest

from vane_agent.app.training import (
    TASKS,
    Example,
    format_report,
    read_examples,
    score,
    split,
)
from vane_agent.testing import StubClassifier

TRAINING = Path(__file__).resolve().parents[2] / "training"
LABELS = {
    "injection": {"benign", "injection"},
    "answerability": {"answerable", "ambiguous", "unanswerable"},
}


@pytest.mark.parametrize("task", TASKS)
def test_the_shipped_examples_cover_every_label(task: str) -> None:
    examples = read_examples(TRAINING / f"{task}.jsonl")
    counts = Counter(example.label for example in examples)

    assert set(counts) == LABELS[task]
    assert min(counts.values()) >= 20
    assert len({example.text.casefold() for example in examples}) == len(examples)


@pytest.mark.parametrize(
    "line",
    ["nonsense", '{"text": "x"}', '{"text": "", "label": "a"}', '{"text": "x", "label": 3}', "[]"],
)
def test_a_bad_line_is_reported_with_its_number(tmp_path: Path, line: str) -> None:
    path = tmp_path / "bad.jsonl"
    path.write_text('{"text": "fine", "label": "a"}\n\n' + line + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match=r"bad\.jsonl:3"):
        read_examples(path)


def examples(label: str, count: int) -> list[Example]:
    return [Example(f"{label} {n}", label) for n in range(count)]


def test_the_split_holds_out_a_share_of_every_label() -> None:
    train, held = split(examples("a", 40) + examples("b", 8))

    assert Counter(e.label for e in held) == {"a": 10, "b": 2}
    assert Counter(e.label for e in train) == {"a": 30, "b": 6}
    assert not set(train) & set(held)


def test_the_split_does_not_depend_on_the_order_of_the_file() -> None:
    data = examples("a", 20) + examples("b", 20)

    assert split(data) == split(list(reversed(data)))


def test_precision_and_recall_per_label() -> None:
    classifier = StubClassifier("a", ("a", "b", "c"))
    classifier.answer("b1", "b", 1.0)
    held = [Example("a1", "a"), Example("b1", "b"), Example("b2", "b")]

    scores = {s.label: s for s in score(classifier, held)}

    assert (scores["a"].precision, scores["a"].recall, scores["a"].support) == (0.5, 1.0, 1)
    assert (scores["b"].precision, scores["b"].recall, scores["b"].support) == (1.0, 0.5, 2)


def test_the_report_is_a_table() -> None:
    classifier = StubClassifier("a", ("a", "b"))

    report = format_report("injection", score(classifier, [Example("x", "a")]), trained=3, held=1)

    assert "injection: 3 training, 1 held out" in report
    assert "precision" in report
    assert "recall" in report
