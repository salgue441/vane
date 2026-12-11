"""The last node: put what happened into an answer."""

from vane_agent.app.deps import AgentDeps
from vane_agent.app.state import AgentState
from vane_agent.domain.answer import Answer, Route
from vane_agent.domain.checks import result_caveats
from vane_agent.domain.results import QueryResult
from vane_agent.domain.synthesis import NO_DATA_TEXT, answer_text, failure_text


def synthesize(state: AgentState, deps: AgentDeps) -> AgentState:
    """Build the answer from a template: a refusal, no data, rows or a failure."""
    refusal = state.get("refusal")
    if refusal is not None:
        return {"answer": Answer(refusal, state["refusal_text"])}
    if state.get("no_data"):
        return {"answer": Answer(Route.ANSWER, NO_DATA_TEXT)}
    outcome = _rows(state)
    if outcome is None:
        problem = state.get("problem") or "unknown"
        return {"answer": _answer(state, failure_text(state["attempts"], problem))}
    sql, result = outcome
    caveats = state["health_caveats"] + result_caveats(
        result, enforced_limit=deps.settings.query.default_limit
    )
    text = answer_text(result, caveats)
    return {"answer": _answer(state, text, sql=sql, result=result, caveats=caveats)}


def _rows(state: AgentState) -> tuple[str, QueryResult] | None:
    """Pick the query and rows to report: the latest success, else a held empty result."""
    sql, result = state.get("executable"), state.get("result")
    if sql is not None and result is not None and state.get("problem") is None:
        return sql, result
    empty = state.get("empty")
    return None if empty is None else (empty["sql"], empty["result"])


def _answer(
    state: AgentState,
    text: str,
    **found: object,
) -> Answer:
    return Answer(
        Route.ANSWER,
        text,
        attempts=state["attempts"],
        snapshot_run_id=state["run_id"],
        usage=state["usage"],
        **found,  # type: ignore[arg-type]  # the keyword arguments of Answer
    )
