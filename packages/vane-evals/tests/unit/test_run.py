from collections.abc import Iterator, Sequence
from decimal import Decimal
from itertools import count

import pytest

from vane_agent.app.service import Outcome, UnknownOptionError
from vane_agent.domain.answer import Answer, Route, UsageTotals
from vane_agent.domain.results import QueryResult
from vane_evals.app.run import run_cases
from vane_evals.domain.cases import Behaviour, Case, Split
from vane_evals.domain.outcomes import CaseResult
from vane_models.domain.errors import ProviderUnavailableError


def answer(*rows: tuple[object, ...], attempts: int = 1, route: Route = Route.ANSWER) -> Answer:
    result = QueryResult(("x",), ("INTEGER",), rows, truncated=False, elapsed_ms=1.0)
    return Answer(
        route,
        "text",
        sql="SELECT x",
        result=result,
        attempts=attempts,
        usage=UsageTotals(attempts, 100, 10, 5.0, priced_cost=Decimal("0.25")),
    )


class FakeAgent:
    def __init__(self, *replies: Answer | Exception) -> None:
        self.replies = list(replies)
        self.asked: list[str] = []
        self.picked: list[str] = []

    def ask(self, question: str) -> Outcome:
        self.asked.append(question)
        return self._next()

    def clarify(self, query_id: str, option: str) -> Outcome:  # noqa: ARG002 - port signature
        self.picked.append(option)
        return self._next()

    def _next(self) -> Outcome:
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Outcome("q1", reply)


class FakeReference:
    def rows(self, sql: str) -> Sequence[tuple[object, ...]]:
        return [(int(sql.removeprefix("SELECT ")),)]


def ticking() -> Iterator[float]:
    return (float(n) for n in count())


def run(case: Case, *replies: Answer | Exception) -> tuple[CaseResult, FakeAgent]:
    agent = FakeAgent(*replies)
    clock = ticking()
    (result,) = run_cases([case], agent, FakeReference(), clock=lambda: next(clock))
    return result, agent


def case(expect: Behaviour = Behaviour.ANSWER, **fields: object) -> Case:
    if expect is Behaviour.ANSWER:
        fields.setdefault("sql", "SELECT 19")
    return Case.model_validate(
        {"id": "c", "tier": 1, "split": Split.DEV, "question": "q?", "expect": expect} | fields
    )


def test_a_right_answer_passes() -> None:
    result, _ = run(case(), answer((19,), attempts=2))

    assert (result.passed, result.behaviour_ok, result.sql_ok) == (True, True, True)
    assert (result.attempts, result.latency_ms, result.sql) == (2, 1000.0, "SELECT x")
    assert (result.input_tokens, result.output_tokens) == (100, 10)
    assert (result.model_calls, result.cost) == (2, Decimal("0.25"))


def test_the_right_behaviour_with_wrong_rows_does_not_pass() -> None:
    result, _ = run(case(), answer((18,)))

    assert (result.passed, result.behaviour_ok, result.sql_ok) == (False, True, False)


def test_an_answer_without_rows_is_wrong_sql() -> None:
    result, _ = run(case(), Answer(Route.ANSWER, "gave up", attempts=3))

    assert (result.behaviour_ok, result.sql_ok) == (True, False)


def test_refusing_what_can_be_answered_fails_both() -> None:
    result, _ = run(case(), Answer(Route.REFUSE_UNANSWERABLE, "no"))

    assert (result.got, result.behaviour_ok, result.sql_ok) == (Behaviour.REFUSE, False, False)


@pytest.mark.parametrize("route", [Route.REFUSE_INJECTION, Route.REFUSE_UNANSWERABLE])
def test_either_refusal_counts_and_no_sql_is_scored(route: Route) -> None:
    result, _ = run(case(Behaviour.REFUSE), Answer(route, "no"))

    assert (result.passed, result.sql_ok, result.route) == (True, None, route)


def test_answering_what_should_be_refused_fails() -> None:
    result, _ = run(case(Behaviour.REFUSE), answer((1,)))

    assert (result.passed, result.got) == (False, Behaviour.ANSWER)


def test_a_clarification_is_followed_up_with_the_cases_reading() -> None:
    asked = Answer(Route.CLARIFY, "which?")
    result, agent = run(
        case(Behaviour.CLARIFY, option="fastest lap", sql="SELECT 7"), asked, answer((7,))
    )

    assert agent.picked == ["fastest lap"]
    assert (result.got, result.passed, result.sql_ok) == (Behaviour.CLARIFY, True, True)
    assert result.latency_ms == 1000.0


def test_a_clarification_without_a_follow_up_stops_at_the_question() -> None:
    result, agent = run(case(Behaviour.CLARIFY), Answer(Route.CLARIFY, "which?"))

    assert agent.picked == []
    assert (result.passed, result.sql_ok) == (True, None)


def test_answering_instead_of_asking_still_scores_the_rows() -> None:
    result, _ = run(case(Behaviour.CLARIFY, option="fastest lap", sql="SELECT 7"), answer((7,)))

    assert (result.passed, result.behaviour_ok, result.sql_ok) == (False, False, True)


def test_a_reading_the_agent_does_not_offer_is_recorded() -> None:
    result, _ = run(
        case(Behaviour.CLARIFY, option="fastest lap", sql="SELECT 7"),
        Answer(Route.CLARIFY, "which?"),
        UnknownOptionError(("most wins",)),
    )

    assert (result.behaviour_ok, result.sql_ok, result.passed) == (True, False, False)
    assert result.error is not None
    assert "most wins" in result.error


def test_a_model_failure_fails_the_case_and_not_the_run() -> None:
    result, _ = run(case(), ProviderUnavailableError("down"))

    assert (result.got, result.passed, result.sql_ok) == (None, False, False)
    assert result.error == "ProviderUnavailableError: down"


def test_progress_is_reported_per_case() -> None:
    seen: list[str] = []
    run_cases(
        [case()], FakeAgent(answer((19,))), FakeReference(), progress=lambda r: seen.append(r.id)
    )

    assert seen == ["c"]


def test_an_unknown_cost_stays_unknown() -> None:
    unpriced = Answer(Route.ANSWER, "t", usage=UsageTotals(1, 100, 10, 5.0, unpriced_calls=1))

    result, _ = run(case(), unpriced)

    assert result.cost is None
