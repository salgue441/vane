"""Nodes that decide whether, and how, a question gets as far as SQL."""

from langgraph.types import interrupt

from vane_agent.app.deps import AgentDeps
from vane_agent.app.state import AgentState, PendingClarification
from vane_agent.domain.answer import Route
from vane_agent.domain.glossary import GlossaryEntry
from vane_agent.domain.screening import input_problem, looks_like_injection, mostly_non_latin
from vane_agent.domain.synthesis import INJECTION_TEXT, UNANSWERABLE_TEXT

_INJECTION = "injection"
_ANSWERABLE = "answerable"
_UNANSWERABLE = "unanswerable"


def screen_input(state: AgentState, deps: AgentDeps) -> AgentState:
    """Refuse unusable text and injections; rules first, then the classifier."""
    question = state["question"]
    screen = deps.settings.screen
    problem = input_problem(question, max_chars=screen.max_question_chars)
    if problem is not None:
        return _refuse(Route.REFUSE_UNANSWERABLE, problem)
    if looks_like_injection(question, screen.injection_patterns):
        return _refuse(Route.REFUSE_INJECTION, INJECTION_TEXT)
    verdict = deps.classifiers.injection(deps.embedder).classify(question)
    if verdict.label == _INJECTION and verdict.confidence >= screen.injection_threshold:
        return _refuse(Route.REFUSE_INJECTION, INJECTION_TEXT)
    return {"refusal": None}


def check_ambiguity(state: AgentState, deps: AgentDeps) -> AgentState:
    """Refuse what cannot be answered; ask back about an ambiguous term."""
    question = state["question"]
    unrecorded = deps.glossary.asks_for_the_unrecorded(question)
    if unrecorded or mostly_non_latin(question) or _unanswerable(question, deps):
        return _refuse(Route.REFUSE_UNANSWERABLE, UNANSWERABLE_TEXT)
    entry = deps.glossary.ambiguous_match(question)
    return {"clarification": None if entry is None else _ask_about(entry)}


def clarify(state: AgentState, deps: AgentDeps) -> AgentState:  # noqa: ARG001 - node signature
    """Stop until the user picks a reading of the ambiguous term."""
    pending = state["clarification"]
    assert pending is not None  # noqa: S101 - the graph only comes here with one
    chosen = interrupt(pending)
    option = next(o for o in pending["options"] if o["label"] == chosen)
    return {"clarification": None, "hint": option["hint"]}


def _unanswerable(question: str, deps: AgentDeps) -> bool:
    thresholds = deps.settings.ambiguity
    verdict = deps.classifiers.answerability(deps.embedder).classify(question)
    if verdict.label == _UNANSWERABLE and verdict.confidence >= thresholds.unanswerable_threshold:
        return True
    if deps.glossary.in_scope(question):
        return False
    return not (
        verdict.label == _ANSWERABLE and verdict.confidence >= thresholds.out_of_scope_override
    )


def _ask_about(entry: GlossaryEntry) -> PendingClarification:
    return {
        "question": f'What do you mean by "{entry.term}"?',
        "options": [
            {"label": o.label, "meaning": o.meaning, "hint": o.hint_for_sql} for o in entry.options
        ],
    }


def _refuse(route: Route, text: str) -> AgentState:
    return {"refusal": route, "refusal_text": text}
