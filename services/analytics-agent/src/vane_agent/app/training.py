"""Labelled examples, the held-out split and the scores of a trained classifier."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from vane_models.ports.classifier import TextClassifier

TASKS = ("injection", "answerability")
"""The classifiers the agent trains, each from ``<task>.jsonl``."""

_HOLD_OUT_EVERY = 4


@dataclass(frozen=True, slots=True)
class Example:
    """One labelled text."""

    text: str
    label: str


@dataclass(frozen=True, slots=True)
class LabelScore:
    """How well one label was predicted.

    Attributes:
        label: The label.
        precision: Share of predictions of this label that were right.
        recall: Share of examples of this label that were found.
        support: Examples of this label scored.

    """

    label: str
    precision: float
    recall: float
    support: int


def read_examples(path: Path) -> list[Example]:
    """Read a JSON Lines file of ``{"text": ..., "label": ...}``.

    Raises:
        OSError: The file cannot be read.
        ValueError: A line is not such an object; the message names it.

    """
    examples = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            examples.append(_example(line, f"{path.name}:{number}"))
    return examples


def split(examples: Sequence[Example]) -> tuple[list[Example], list[Example]]:
    """Hold out a quarter of every label.

    Which examples are held out depends only on their text, so the split is the
    same on every run and every machine.

    Returns:
        The training examples and the held-out ones.

    """
    by_label: defaultdict[str, list[Example]] = defaultdict(list)
    for example in examples:
        by_label[example.label].append(example)
    train: list[Example] = []
    held: list[Example] = []
    for label in sorted(by_label):
        shuffled = sorted(by_label[label], key=_digest)
        for position, example in enumerate(shuffled):
            (held if position % _HOLD_OUT_EVERY == 0 else train).append(example)
    return train, held


def score(classifier: TextClassifier, examples: Sequence[Example]) -> list[LabelScore]:
    """Precision and recall of ``classifier`` on ``examples``, per label."""
    pairs = [(example.label, classifier.classify(example.text).label) for example in examples]
    scores = []
    for label in sorted({label for pair in pairs for label in pair}):
        right = sum(1 for truth, guess in pairs if truth == guess == label)
        guessed = sum(1 for _, guess in pairs if guess == label)
        actual = sum(1 for truth, _ in pairs if truth == label)
        scores.append(LabelScore(label, right / max(guessed, 1), right / max(actual, 1), actual))
    return scores


def format_report(task: str, scores: Sequence[LabelScore], *, trained: int, held: int) -> str:
    """Render the scores of one task as a small table."""
    lines = [
        f"{task}: {trained} training, {held} held out",
        f"  {'label':<14} {'precision':>9} {'recall':>7} {'support':>8}",
    ]
    lines += [
        f"  {s.label:<14} {s.precision:>9.2f} {s.recall:>7.2f} {s.support:>8}" for s in scores
    ]
    return "\n".join(lines)


def _digest(example: Example) -> str:
    return hashlib.sha256(example.text.encode("utf-8")).hexdigest()


def _example(line: str, where: str) -> Example:
    try:
        document = json.loads(line)
    except ValueError as error:
        raise ValueError(f"{where}: not JSON") from error
    if isinstance(document, dict):
        text, label = document.get("text"), document.get("label")
        if isinstance(text, str) and isinstance(label, str) and text and label:
            return Example(text, label)
    raise ValueError(f'{where}: expected {{"text": ..., "label": ...}}')
