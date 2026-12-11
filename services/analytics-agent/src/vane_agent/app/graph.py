"""How the nodes are wired. LangGraph orders them and keeps the checkpoints.

::

    screen_input -> check_ambiguity -> [clarify] -> retrieve_context -> generate_sql
    generate_sql -> guard_sql -> execute -> check_result -> synthesize
    guard_sql / execute failed, or the result was empty -> reflect -> guard_sql

A refusal, a missing snapshot, or running out of attempts goes straight to
``synthesize``.
"""

from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from vane_agent.app.deps import AgentDeps
from vane_agent.app.nodes import intake, query
from vane_agent.app.nodes.synthesize import synthesize
from vane_agent.app.state import AgentState

type Node = Callable[[AgentState, AgentDeps], AgentState]
type AgentGraph = CompiledStateGraph[AgentState, AgentDeps, AgentState, AgentState]

_NODES: tuple[Node, ...] = (
    intake.screen_input,
    intake.check_ambiguity,
    intake.clarify,
    query.retrieve_context,
    query.generate_sql,
    query.guard_sql,
    query.execute,
    query.check_result,
    query.reflect,
    synthesize,
)


def build_graph(checkpointer: BaseCheckpointSaver[Any]) -> AgentGraph:
    """Compile the agent's state machine."""
    graph: StateGraph[AgentState, AgentDeps, AgentState, AgentState] = StateGraph(
        AgentState, context_schema=AgentDeps
    )
    for node in _NODES:
        graph.add_node(node.__name__, _Bound(node))
    graph.add_edge(START, "screen_input")
    graph.add_conditional_edges("screen_input", _after_screen, ["check_ambiguity", "synthesize"])
    graph.add_conditional_edges(
        "check_ambiguity", _after_ambiguity, ["clarify", "retrieve_context", "synthesize"]
    )
    graph.add_edge("clarify", "retrieve_context")
    graph.add_conditional_edges("retrieve_context", _after_context, ["generate_sql", "synthesize"])
    graph.add_edge("generate_sql", "guard_sql")
    graph.add_edge("reflect", "guard_sql")
    graph.add_conditional_edges("guard_sql", _after_guard, ["execute", "reflect", "synthesize"])
    graph.add_conditional_edges(
        "execute", _after_execute, ["check_result", "reflect", "synthesize"]
    )
    graph.add_conditional_edges("check_result", _after_check, ["reflect", "synthesize"])
    graph.add_edge("synthesize", END)
    return graph.compile(checkpointer=checkpointer)


class _Bound:
    """Gives a node its dependencies from the context of the running question."""

    def __init__(self, node: Node) -> None:
        self._node = node

    def __call__(self, state: AgentState, *, runtime: Runtime[AgentDeps]) -> AgentState:
        return self._node(state, runtime.context)


def _after_screen(state: AgentState) -> str:
    return "synthesize" if state.get("refusal") else "check_ambiguity"


def _after_ambiguity(state: AgentState) -> str:
    if state.get("refusal"):
        return "synthesize"
    return "clarify" if state.get("clarification") else "retrieve_context"


def _after_context(state: AgentState) -> str:
    return "synthesize" if state.get("no_data") else "generate_sql"


def _after_guard(state: AgentState, runtime: Runtime[AgentDeps]) -> str:
    executable = state.get("executable")
    if executable is None:
        return _retry_or_give_up(state, runtime.context)
    empty = state.get("empty")
    # The model confirmed the empty result by sending the same query again.
    return "synthesize" if empty and empty["sql"] == executable else "execute"


def _after_execute(state: AgentState, runtime: Runtime[AgentDeps]) -> str:
    if state.get("problem") is None:
        return "check_result"
    return _retry_or_give_up(state, runtime.context)


def _after_check(state: AgentState) -> str:
    empty, result = state.get("empty"), state.get("result")
    # Marked just now: the held result is the one on the table.
    fresh = empty is not None and result is empty["result"]
    return "reflect" if fresh else "synthesize"


def _retry_or_give_up(state: AgentState, deps: AgentDeps) -> str:
    # While confirming an empty result, a bad revision keeps the empty result:
    # an empty answer never costs more than that one extra attempt.
    if state.get("empty") or state["attempts"] >= deps.settings.generation.max_attempts:
        return "synthesize"
    return "reflect"
