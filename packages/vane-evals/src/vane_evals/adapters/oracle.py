"""A scripted model that knows every answer, to test the harness without a real one.

It replies with the case's reference query, and its classifiers call a question
unanswerable exactly when the case expects a refusal. Everything else is the
real agent: glossary, guard, sandbox, snapshot and scoring.
"""

import json
import re
from collections.abc import Sequence

from vane_agent.testing import StubClassifier, StubClassifiers
from vane_evals.domain.cases import Behaviour, Case
from vane_models.app.registry import Environment, ProviderRegistry
from vane_models.app.settings import ModelSection
from vane_models.domain.chat import ChatRequest
from vane_models.ports.chat import ChatModel
from vane_models.providers import default_registry
from vane_models.testing import ScriptedChatModel

PROVIDER = "scripted"
_QUESTION = re.compile(r"<question>\n(.*)\n</question>", re.DOTALL)


def oracle_registry(cases: Sequence[Case]) -> ProviderRegistry:
    """Return the shipped providers plus a ``scripted`` chat model answering ``cases``."""
    answers = {_as_prompted(c.question): c.sql for c in cases if c.sql is not None}

    def reply(request: ChatRequest) -> str:
        found = next(filter(None, (_QUESTION.search(m.content) for m in request.messages)), None)
        sql = answers.get(found.group(1) if found else "", "SELECT 1 AS unknown_question")
        return json.dumps({"sql": sql, "reasoning_summary": "reference query"})

    def scripted(section: ModelSection, env: Environment) -> ChatModel:  # noqa: ARG001
        return ScriptedChatModel(responder=reply)

    registry = default_registry()
    registry.register_chat(PROVIDER, scripted)
    return registry


def oracle_classifiers(cases: Sequence[Case]) -> StubClassifiers:
    """Return classifiers that refuse exactly the questions that should be refused."""
    injection = StubClassifier("benign", ("benign", "injection"))
    answerability = StubClassifier("answerable", ("ambiguous", "answerable", "unanswerable"))
    for case in cases:
        if case.expect is Behaviour.REFUSE:
            answerability.answer(case.question, "unanswerable", 1.0)
    return StubClassifiers(injection, answerability)


def _as_prompted(question: str) -> str:
    """Return the question as the prompt carries it, with angle brackets replaced."""
    return question.replace("<", "(").replace(">", ")")
