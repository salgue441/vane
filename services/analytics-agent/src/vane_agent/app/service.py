"""The agent as a service: ask a question, or answer its question back."""

import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from vane_agent.app.deps import AgentDeps
from vane_agent.app.graph import build_graph
from vane_agent.app.state import AgentState, PendingClarification
from vane_agent.domain.answer import Answer, Clarification, ClarificationOption, Route, UsageTotals


class UnknownQueryError(LookupError):
    """No question with that id is waiting for a clarification."""


class UnknownOptionError(ValueError):
    """The reply is not one of the options offered.

    Attributes:
        options: The accepted labels.

    """

    def __init__(self, options: tuple[str, ...]) -> None:
        """List the accepted labels."""
        super().__init__(f"choose one of: {', '.join(options)}")
        self.options = options


@dataclass(frozen=True, slots=True)
class Outcome:
    """An answer, or a question back, under the id of the question."""

    query_id: str
    answer: Answer


class AgentService:
    """Runs questions through the graph."""

    def __init__(
        self,
        checkpointer: BaseCheckpointSaver[Any],
        pin: Callable[[], AgentDeps],
        *,
        max_pending: int = 100,
    ) -> None:
        """Create the service.

        Args:
            checkpointer: Keeps the state of questions awaiting a reply.
            pin: Returns the dependencies in force now; called once per request.
            max_pending: Most unanswered clarifications kept; the oldest are
                forgotten first.

        """
        self._checkpointer = checkpointer
        self._graph = build_graph(checkpointer)
        self._pin = pin
        self._max_pending = max_pending
        self._pending: OrderedDict[str, None] = OrderedDict()
        self._resuming: set[str] = set()
        self._lock = threading.Lock()

    def ask(self, question: str) -> Outcome:
        """Answer ``question``, or ask back when it is ambiguous.

        Raises:
            ModelError: A model could not be reached.

        """
        query_id = uuid.uuid4().hex
        start: AgentState = {"question": question, "attempts": 0, "usage": UsageTotals()}
        return self._run(query_id, start, self._pin())

    def clarify(self, query_id: str, option: str) -> Outcome:
        """Resume a question with the reading the user chose.

        Raises:
            UnknownQueryError: Nothing is waiting under ``query_id``.
            UnknownOptionError: ``option`` was not offered.
            ModelError: A model could not be reached.

        """
        with self._lock:
            if query_id in self._resuming:
                raise UnknownQueryError(query_id)
            self._resuming.add(query_id)
        try:
            label = _matching(self._waiting(query_id), option)
            return self._run(query_id, Command(resume=label), self._pin())
        finally:
            with self._lock:
                self._resuming.discard(query_id)

    def _waiting(self, query_id: str) -> PendingClarification:
        state = self._graph.get_state(_config(query_id))
        if "clarify" not in state.next:
            raise UnknownQueryError(query_id)
        pending: PendingClarification = state.values["clarification"]
        return pending

    def _run(self, query_id: str, start: AgentState | Command[Any], deps: AgentDeps) -> Outcome:
        config = _config(query_id)
        # Each attempt is at most four steps; the rest of the graph is under ten.
        config["recursion_limit"] = 10 + 4 * deps.settings.generation.max_attempts
        waiting = False
        try:
            state = self._graph.invoke(start, config, context=deps, durability="exit")
            waiting = "__interrupt__" in state
            if waiting:
                self._remember(query_id)
                return Outcome(query_id, _question_back(state["clarification"]))
            return Outcome(query_id, state["answer"])
        finally:
            if not waiting:
                self._forget(query_id)

    def _remember(self, query_id: str) -> None:
        with self._lock:
            self._pending[query_id] = None
            dropped = [
                self._pending.popitem(last=False)[0]
                for _ in range(len(self._pending) - self._max_pending)
            ]
        for old in dropped:
            self._checkpointer.delete_thread(old)

    def _forget(self, query_id: str) -> None:
        with self._lock:
            self._pending.pop(query_id, None)
        self._checkpointer.delete_thread(query_id)


def _config(query_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": query_id}}


def _matching(pending: PendingClarification, option: str) -> str:
    labels = tuple(o["label"] for o in pending["options"])
    wanted = option.strip().casefold()
    for label in labels:
        if label.casefold() == wanted:
            return label
    raise UnknownOptionError(labels)


def _question_back(pending: PendingClarification) -> Answer:
    options = tuple(ClarificationOption(o["label"], o["meaning"]) for o in pending["options"])
    return Answer(
        Route.CLARIFY,
        pending["question"],
        clarification=Clarification(pending["question"], options),
    )
