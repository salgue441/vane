"""Nodes that turn a question into rows: retrieve, write, guard, run, check, repair."""

import logging
import re

from vane_agent.app.deps import AgentDeps
from vane_agent.app.state import AgentState
from vane_agent.domain.catalog import Catalog
from vane_agent.domain.checks import health_caveats
from vane_agent.domain.errors import ExecutionError
from vane_agent.domain.guard import guard
from vane_agent.domain.hints import column_hint
from vane_agent.domain.prompts import (
    REPLY_SCHEMA,
    BadReplyError,
    PromptContext,
    generation_messages,
    parse_reply,
    repair_messages,
)
from vane_agent.domain.results import GuardViolation
from vane_models.app.build import price_table
from vane_models.domain.chat import ChatRequest, Message
from vane_models.domain.errors import ModelOutputError

logger = logging.getLogger(__name__)

_CONFIRM_EMPTY = (
    "That query ran and returned no rows. If no rows is the right answer, reply with the "
    "same query. If it filtered on a wrong value or joined wrongly, reply with a revised query."
)
_VIOLATIONS = {
    GuardViolation.NOT_PARSEABLE: "it is not valid DuckDB SQL",
    GuardViolation.MULTIPLE_STATEMENTS: "it holds more than one statement",
    GuardViolation.NOT_A_SELECT: "it is not a SELECT",
    GuardViolation.WRITE_OR_DDL: "it would change data or the schema",
    GuardViolation.FORBIDDEN_FUNCTION: "it calls a function that is not allowed",
    GuardViolation.UNKNOWN_TABLE: "it reads a table that is not in the schema",
    GuardViolation.NON_GOLD_SCHEMA: "it names a schema; use bare table names",
    GuardViolation.EXTERNAL_ACCESS: "it reaches outside the database",
    GuardViolation.TOO_COMPLEX: "it is too complex or builds values that are too large",
    GuardViolation.INVALID_LIMIT: "its LIMIT must be a plain number",
}


def retrieve_context(state: AgentState, deps: AgentDeps) -> AgentState:
    """Pin the current snapshot, find the tables the question needs, read the health."""
    snapshot = deps.snapshots.current()
    if snapshot is None:
        return {"no_data": True}
    catalog = deps.snapshots.catalog(snapshot)
    if not catalog.tables:
        return {"no_data": True}
    index = deps.index_cache.get(
        snapshot.run_id, lambda: catalog, deps.embedder, embedder_key=id(deps.embedder)
    )
    query = " ".join(filter(None, (state["question"], state.get("hint"))))
    hits = [hit.table for hit in index.search(query, deps.settings.retrieval.top_k)]
    tables = _with_joined(catalog, hits or sorted(catalog.tables))
    thresholds = deps.settings.health
    caveats = health_caveats(
        deps.snapshots.health(),
        now=deps.now(),
        stale_after_seconds=thresholds.stale_after_seconds,
        max_dlq_zscore=thresholds.max_dlq_zscore,
    )
    return {"run_id": snapshot.run_id, "schema": catalog.render(tables), "health_caveats": caveats}


def generate_sql(state: AgentState, deps: AgentDeps) -> AgentState:
    """Ask the model for a first query."""
    return _ask_model(state, deps, generation_messages(_context(state, deps)))


def reflect(state: AgentState, deps: AgentDeps) -> AgentState:
    """Ask the model for a better query, telling it what went wrong."""
    problem = state.get("problem") or _CONFIRM_EMPTY
    messages = repair_messages(_context(state, deps), state.get("sql"), problem)
    return _ask_model(state, deps, messages)


def guard_sql(state: AgentState, deps: AgentDeps) -> AgentState:
    """Check the proposed query; only the guard's own output may run."""
    sql = state.get("sql")
    if sql is None:
        return {"executable": None}
    catalog = deps.snapshots.catalog(deps.snapshots.open(state["run_id"]))
    limits = deps.settings.query
    verdict = guard(
        sql,
        catalog,
        default_limit=limits.default_limit,
        max_limit=limits.max_limit,
        max_nodes=limits.max_nodes,
    )
    if verdict.sql is None:
        reasons = "; ".join(f"{v.value} ({_VIOLATIONS[v]})" for v in verdict.violations)
        logger.info("guard rejected a query: %s", reasons)
        return {"executable": None, "problem": f"The query was rejected: {reasons}."}
    return {"executable": verdict.sql}


def execute(state: AgentState, deps: AgentDeps) -> AgentState:
    """Run the guarded query on the pinned snapshot."""
    sql = state["executable"]
    assert sql is not None  # noqa: S101 - the graph only comes here with one
    limits = deps.settings.query
    snapshot = deps.snapshots.open(state["run_id"])
    try:
        result = deps.engine.run(
            sql,
            snapshot,
            timeout_seconds=limits.timeout_seconds,
            max_rows=limits.max_limit,
        )
    except ExecutionError as error:
        logger.info("a query failed: %s", error.kind)
        problem = f"The query failed ({error.kind}): {error.message}"
        hint = column_hint(error.message, deps.snapshots.catalog(snapshot))
        return {"result": None, "problem": " ".join(filter(None, (problem, hint)))}
    return {"result": result, "problem": None}


def check_result(state: AgentState, deps: AgentDeps) -> AgentState:
    """Mark a first empty result for one confirming pass, if an attempt is left."""
    result, sql = state.get("result"), state.get("executable")
    assert result is not None  # noqa: S101 - the graph only comes here with one
    assert sql is not None  # noqa: S101 - likewise
    worth_asking = not result.rows and state.get("empty") is None
    if worth_asking and state["attempts"] < deps.settings.generation.max_attempts:
        return {"empty": {"sql": sql, "result": result}, "problem": None}
    return {}


def _ask_model(state: AgentState, deps: AgentDeps, messages: list[Message]) -> AgentState:
    settings = deps.settings.generation
    request = ChatRequest(
        messages,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        json_schema=REPLY_SCHEMA,
    )
    usage = state["usage"]
    update: AgentState = {"attempts": state["attempts"] + 1, "executable": None}
    try:
        reply = deps.chat.complete(request)
    except ModelOutputError as error:
        return update | _unusable(str(error)) | {"usage": usage.add_failed_call()}
    prices = price_table(deps.settings.models)
    update["usage"] = usage.add(reply, prices.quote(reply.provider, reply.model, reply.usage))
    try:
        return update | {"sql": parse_reply(reply.text), "problem": None}
    except BadReplyError as error:
        return update | _unusable(str(error))


def _unusable(reason: str) -> AgentState:
    return {"sql": None, "problem": f"Your reply could not be used: {reason}."}


def _context(state: AgentState, deps: AgentDeps) -> PromptContext:
    return PromptContext(
        question=state["question"],
        schema=state["schema"],
        definitions=deps.glossary.definitions(),
        hint=state.get("hint"),
        row_limit=deps.settings.query.default_limit,
    )


def _with_joined(catalog: Catalog, tables: list[str]) -> list[str]:
    """Add the tables the chosen ones join to, which usually hold the names."""
    chosen = list(tables)
    for name in tables:
        joins = " ".join(catalog.table(name).joins)
        chosen += [
            other.name
            for other in catalog.tables.values()
            if other.name not in chosen and re.search(rf"\b{re.escape(other.name)}\b", joins)
        ]
    return chosen
