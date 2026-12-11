"""Put every case to the agent and score what comes back."""

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace

from vane_agent.app.service import UnknownOptionError, UnknownQueryError
from vane_agent.domain.answer import Answer, Route
from vane_evals.domain.cases import Behaviour, Case
from vane_evals.domain.compare import rows_match
from vane_evals.domain.outcomes import CaseResult
from vane_evals.ports.agent import Agent
from vane_evals.ports.reference import Reference
from vane_models.domain.errors import ModelError

_BEHAVIOUR = {
    Route.ANSWER: Behaviour.ANSWER,
    Route.CLARIFY: Behaviour.CLARIFY,
    Route.REFUSE_INJECTION: Behaviour.REFUSE,
    Route.REFUSE_UNANSWERABLE: Behaviour.REFUSE,
}


def run_cases(
    cases: Iterable[Case],
    agent: Agent,
    reference: Reference,
    *,
    clock: Callable[[], float] = time.perf_counter,
    progress: Callable[[CaseResult], None] | None = None,
) -> list[CaseResult]:
    """Run the cases one at a time.

    A case the agent cannot finish is recorded as failed; the run goes on.

    Args:
        cases: What to ask.
        agent: The agent under test.
        reference: Gives the right rows.
        clock: Seconds, for latency.
        progress: Called with each result as it is ready.

    Returns:
        One result per case, in order.

    """
    results = []
    for case in cases:
        result = _run(case, agent, reference, clock)
        if progress is not None:
            progress(result)
        results.append(result)
    return results


def _run(case: Case, agent: Agent, reference: Reference, clock: Callable[[], float]) -> CaseResult:
    expected = None if case.sql is None else reference.rows(case.sql)
    first: Answer | None = None
    final: Answer | None = None
    error: str | None = None
    started = clock()
    try:
        outcome = agent.ask(case.question)
        first = final = outcome.answer
        if first.route is Route.CLARIFY and case.option is not None:
            final = None
            final = agent.clarify(outcome.query_id, case.option).answer
    except (ModelError, UnknownOptionError, UnknownQueryError) as failure:
        error = f"{type(failure).__name__}: {failure}"
    latency_ms = (clock() - started) * 1000
    base = CaseResult(
        case.id,
        case.tier,
        case.split,
        case.expect,
        None if first is None else _BEHAVIOUR[first.route],
        None if expected is None else _matches(final, expected, ordered=case.ordered),
        latency_ms=latency_ms,
        error=error,
    )
    return base if final is None else _with_answer(base, final)


def _matches(
    answer: Answer | None, expected: Sequence[tuple[object, ...]], *, ordered: bool
) -> bool:
    if answer is None or answer.result is None:
        return False
    return rows_match(expected, answer.result.rows, ordered=ordered)


def _with_answer(result: CaseResult, answer: Answer) -> CaseResult:
    return replace(
        result,
        attempts=answer.attempts,
        input_tokens=answer.usage.input_tokens,
        output_tokens=answer.usage.output_tokens,
        model_calls=answer.usage.calls,
        cost=answer.usage.cost,
        route=answer.route.value,
        sql=answer.sql,
    )
