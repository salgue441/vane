"""Test doubles for code that depends on vane-models ports."""

import threading
from collections.abc import Callable, Iterable

from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Usage

type Scripted = str | ChatResult | Exception
type Responder = Callable[[ChatRequest], str | ChatResult]


def _words(text: str) -> int:
    return len(text.split())


class ScriptedChatModel:
    """A deterministic chat model that replays queued responses.

    Each queued item is a reply text, a full ``ChatResult`` or an exception to
    raise. When the queue is empty the optional ``responder`` computes the
    reply; with neither, the call fails loudly. Every request is recorded.
    """

    def __init__(
        self,
        responses: Iterable[Scripted] = (),
        *,
        responder: Responder | None = None,
        model: str = "scripted",
        provider: str = "scripted",
    ) -> None:
        """Create the model.

        Args:
            responses: Items to replay, oldest first.
            responder: Fallback used once the queue is empty.
            model: Model name reported in results.
            provider: Provider name reported in results.

        """
        self._queue = list(responses)
        self._responder = responder
        self._model = model
        self._provider = provider
        self._lock = threading.Lock()
        self.requests: list[ChatRequest] = []

    def queue(self, *responses: Scripted) -> None:
        """Append more responses to replay."""
        with self._lock:
            self._queue.extend(responses)

    def complete(self, request: ChatRequest) -> ChatResult:
        """Record ``request`` and return, or raise, the next scripted item."""
        with self._lock:
            self.requests.append(request)
            item = self._next(request)
        if isinstance(item, Exception):
            raise item
        return self._as_result(request, item)

    def _next(self, request: ChatRequest) -> Scripted:
        if self._queue:
            return self._queue.pop(0)
        if self._responder is not None:
            return self._responder(request)
        raise LookupError("scripted chat model is exhausted")

    def _as_result(self, request: ChatRequest, item: str | ChatResult) -> ChatResult:
        if isinstance(item, ChatResult):
            return item
        prompt_tokens = sum(_words(m.content) for m in request.messages)
        usage = Usage(prompt_tokens, _words(item))
        return ChatResult(item, usage, self._model, self._provider, 0.0, FinishReason.STOP)
