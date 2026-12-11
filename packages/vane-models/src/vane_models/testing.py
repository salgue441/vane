"""Test doubles for code that depends on vane-models ports."""

import json
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, cast

import httpx

from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Usage
from vane_models.domain.hashing import hash_embedding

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


@dataclass(frozen=True, slots=True)
class FakeTextBlock:
    """A text content block shaped like the Anthropic SDK's."""

    text: str
    type: str = "text"


@dataclass(frozen=True, slots=True)
class FakeUsage:
    """Token counts shaped like the Anthropic SDK's usage object."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class FakeAnthropicMessage:
    """A reply shaped like the Anthropic SDK's ``Message``."""

    content: list[FakeTextBlock]
    usage: FakeUsage
    stop_reason: str | None = "end_turn"
    model: str = "test-model"


class _FakeMessages:
    def __init__(self, owner: "FakeAnthropicClient") -> None:
        self._owner = owner

    def create(self, **kwargs: object) -> FakeAnthropicMessage:
        self._owner.calls.append(kwargs)
        if self._owner.error is not None:
            raise self._owner.error
        return self._owner.reply(kwargs)


class FakeAnthropicClient:
    """Stands in for ``anthropic.Anthropic``: records ``messages.create`` calls.

    It replies with ``text``. When an output format was requested it replies
    with ``structured_text``, or with a sample instance of the requested schema
    when that is not set. Set ``error`` to make every call raise.
    """

    def __init__(
        self,
        text: str = "ok",
        *,
        structured_text: str | None = None,
        error: Exception | None = None,
    ) -> None:
        """Create the fake client."""
        self.text = text
        self.structured_text = structured_text
        self.error = error
        self.stop_reason: str | None = "end_turn"
        self.calls: list[dict[str, object]] = []
        self.messages = _FakeMessages(self)

    def reply(self, kwargs: dict[str, object]) -> FakeAnthropicMessage:
        """Build the reply for one call."""
        text = self._structured(kwargs) if "output_config" in kwargs else self.text
        return FakeAnthropicMessage(
            [FakeTextBlock(text)], FakeUsage(5, 3), stop_reason=self.stop_reason
        )

    def _structured(self, kwargs: dict[str, object]) -> str:
        if self.structured_text is not None:
            return self.structured_text
        config = cast("dict[str, dict[str, Mapping[str, object]]]", kwargs["output_config"])
        schema = config["format"]["schema"]
        return json.dumps(sample_instance(schema))


def sample_instance(schema: Mapping[str, object]) -> object:
    """Build a small value that satisfies the common subset of JSON Schema.

    Understands ``type``, ``enum``, ``properties`` and ``items``; anything else
    yields a string.
    """
    if "enum" in schema:
        return schema["enum"][0]  # type: ignore[index]
    kind = schema.get("type")
    if kind == "object":
        properties = schema.get("properties", {})
        return {name: sample_instance(sub) for name, sub in properties.items()}  # type: ignore[attr-defined]
    if kind == "array":
        return [sample_instance(schema.get("items", {}))]  # type: ignore[arg-type]
    return _SCALARS.get(str(kind), "x")


_SCALARS: dict[str, object] = {"integer": 1, "number": 1.0, "boolean": True, "null": None}

type FakeMode = Literal["ok", "reject", "down"]


def _hash_vector(text: str) -> list[float]:
    return list(hash_embedding(text, 16))


def _transport(
    mode: FakeMode, routes: dict[str, Callable[[dict[str, object]], httpx.Response]], reject: int
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if mode == "reject":
            return httpx.Response(reject, json={"error": "rejected by the fake server"})
        route = routes.get(request.url.path.removeprefix("/v1"))
        if route is None:
            return httpx.Response(404, json={"error": "no such route"})
        return route(json.loads(request.content))

    return httpx.MockTransport(handler)


def _reply_text(schema: object) -> str:
    return json.dumps(sample_instance(schema)) if isinstance(schema, dict) else "pong"


def fake_ollama_transport(mode: FakeMode = "ok") -> httpx.MockTransport:
    """Return an in-process Ollama: ``/api/chat`` and ``/api/embed``.

    ``reject`` answers 404 (unknown model) and ``down`` refuses connections.
    """

    def chat(body: dict[str, object]) -> httpx.Response:
        text = _reply_text(body.get("format"))
        reply = {
            "message": {"role": "assistant", "content": text},
            "done_reason": "stop",
            "prompt_eval_count": 4,
            "eval_count": 2,
        }
        return httpx.Response(200, json=reply)

    def embed(body: dict[str, object]) -> httpx.Response:
        texts: list[str] = body["input"]  # type: ignore[assignment]
        return httpx.Response(200, json={"embeddings": [_hash_vector(t) for t in texts]})

    return _transport(mode, {"/api/chat": chat, "/api/embed": embed}, 404)


def fake_openai_transport(mode: FakeMode = "ok") -> httpx.MockTransport:
    """Return an in-process Chat Completions server: ``/chat/completions`` and ``/embeddings``.

    ``reject`` answers 400 and ``down`` refuses connections.
    """

    def chat(body: dict[str, object]) -> httpx.Response:
        schema = (body.get("response_format") or {}).get("json_schema", {}).get("schema")  # type: ignore[attr-defined]
        message = {"role": "assistant", "content": _reply_text(schema)}
        reply = {
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 2},
        }
        return httpx.Response(200, json=reply)

    def embed(body: dict[str, object]) -> httpx.Response:
        texts: list[str] = body["input"]  # type: ignore[assignment]
        data = [{"index": i, "embedding": _hash_vector(t)} for i, t in enumerate(texts)]
        return httpx.Response(200, json={"data": data})

    return _transport(mode, {"/chat/completions": chat, "/embeddings": embed}, 400)
