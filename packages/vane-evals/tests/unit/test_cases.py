import pytest

from vane_evals.domain.cases import (
    Behaviour,
    Case,
    CaseError,
    Split,
    parse_cases,
)


def document(**changes: object) -> dict[str, object]:
    case: dict[str, object] = {
        "id": "t1-wins",
        "tier": 1,
        "split": "dev",
        "question": "How many races did Max Verstappen win in 2023?",
        "expect": "answer",
        "sql": "SELECT 19",
    }
    case.update(changes)
    return {key: value for key, value in case.items() if value is not None}


def parsed(**changes: object) -> Case:
    (case,) = parse_cases([document(**changes)])
    return case


def test_an_answer_case_carries_its_reference_query() -> None:
    case = parsed()

    assert (case.id, case.tier, case.split) == ("t1-wins", 1, Split.DEV)
    assert (case.expect, case.sql, case.ordered) == (Behaviour.ANSWER, "SELECT 19", False)


def test_an_answer_case_needs_a_reference_query() -> None:
    with pytest.raises(CaseError, match="t1-wins"):
        parsed(sql=None)


def test_a_refusal_has_no_reference_query() -> None:
    assert parsed(expect="refuse", sql=None).sql is None
    with pytest.raises(CaseError):
        parsed(expect="refuse")


@pytest.mark.parametrize("missing", ["option", "sql"])
def test_a_clarification_has_a_reading_and_its_query_or_neither(missing: str) -> None:
    with pytest.raises(CaseError):
        parsed(expect="clarify", **{"option": "fastest lap", missing: None})


def test_a_clarification_may_stop_at_the_question_back() -> None:
    assert parsed(expect="clarify", sql=None).option is None


def test_an_answer_case_takes_no_reading() -> None:
    with pytest.raises(CaseError):
        parsed(option="fastest lap")


@pytest.mark.parametrize(
    "changes",
    [{"tier": 4}, {"expect": "guess"}, {"split": "test"}, {"id": "Has Space"}, {"typo": 1}],
)
def test_a_malformed_case_is_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(CaseError):
        parse_cases([document(**changes)])


@pytest.mark.parametrize(
    "second", [{"question": "Another question?"}, {"id": "t1-other"}], ids=["id", "question"]
)
def test_ids_and_questions_are_unique(second: dict[str, object]) -> None:
    with pytest.raises(CaseError, match="twice"):
        parse_cases([document(), document(**second)])


def test_the_cases_must_be_a_list() -> None:
    with pytest.raises(CaseError):
        parse_cases({"id": "x"})
