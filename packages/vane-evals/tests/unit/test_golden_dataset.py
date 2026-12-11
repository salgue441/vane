"""What the committed dataset must hold, whatever cases are added to it."""

import json
from collections import Counter
from pathlib import Path

from vane_evals.adapters.dataset_files import LOCK_NAME, load_cases
from vane_evals.domain.cases import Behaviour, Split

REPO = Path(__file__).resolve().parents[4]
GOLDEN = REPO / "evals" / "golden"
TRAINING = REPO / "services" / "analytics-agent" / "training"
CASES = load_cases(GOLDEN)


def test_there_are_at_least_fifty_cases_across_three_tiers() -> None:
    tiers = Counter(case.tier for case in CASES)

    assert len(CASES) >= 50
    assert set(tiers) == {1, 2, 3}
    assert min(tiers.values()) >= 15


def test_the_first_two_tiers_are_answered_and_the_third_is_not() -> None:
    assert {case.expect for case in CASES if case.tier < 3} == {Behaviour.ANSWER}
    assert {case.expect for case in CASES if case.tier == 3} == {
        Behaviour.CLARIFY,
        Behaviour.REFUSE,
    }


def test_about_a_third_of_every_tier_is_held_out() -> None:
    for tier in (1, 2, 3):
        members = [case for case in CASES if case.tier == tier]
        held = sum(case.split is Split.HOLDOUT for case in members)

        assert 0.25 <= held / len(members) <= 0.4, tier


def test_no_question_was_used_to_train_a_classifier() -> None:
    trained = {
        json.loads(line)["text"].casefold()
        for path in TRAINING.glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }

    assert [case.id for case in CASES if case.question.casefold() in trained] == []


def test_every_reference_query_has_a_recorded_result() -> None:
    recorded = json.loads((GOLDEN / LOCK_NAME).read_text(encoding="utf-8"))

    assert set(recorded["cases"]) == {case.id for case in CASES if case.sql is not None}
