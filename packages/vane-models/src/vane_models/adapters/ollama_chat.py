"""Chat adapter for the Ollama HTTP API."""

import time
from collections.abc import Callable, Mapping

from vane_models.adapters.http import JsonHttp
from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Usage
from vane_models.domain.errors import ModelOutputError
from vane_models.domain.structured import check_json_output

PROVIDER = "ollama"
DEFAULT_BASE_URL = "http://127.0.0.1:11434"
_FINISH_REASONS = {"stop": FinishReason.STOP, "length": FinishReason.LENGTH}


class OllamaChatModel:
    """``ChatModel`` over ``POST /api/chat`` with ``stream: false``."""

    def __init__(
        self,
        model: str,
        *,
        http: JsonHttp,
        options: Mapping[str, object] | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Create the adapter.

        Args:
            model: Ollama model name, always supplied by configuration.
            http: Client bound to the Ollama base URL.
            options: Default model options (for example ``num_ctx``); sampling
                values in a request take precedence.
            clock: Monotonic clock in seconds, used to measure latency.

        """
        self._model = model
        self._http = http
        self._options = dict(options or {})
        self._clock = clock

    def complete(self, request: ChatRequest) -> ChatResult:
        """Run one chat completion against Ollama."""
        started = self._clock()
        reply = self._http.post("/api/chat", self._payload(request))
        latency_ms = (self._clock() - started) * 1000.0
        text = _content(reply)
        if request.json_schema is not None:
            check_json_output(text, request.json_schema)
        return ChatResult(
            text=text,
            usage=Usage(_count(reply, "prompt_eval_count"), _count(reply, "eval_count")),
            model=self._model,
            provider=PROVIDER,
            latency_ms=latency_ms,
            finish_reason=_FINISH_REASONS.get(str(reply.get("done_reason")), FinishReason.OTHER),
        )

    def _payload(self, request: ChatRequest) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": m.role.value, "content": m.content} for m in request.messages],
            "stream": False,
            "options": self._merged_options(request),
        }
        if request.json_schema is not None:
            payload["format"] = dict(request.json_schema)
        return payload

    def _merged_options(self, request: ChatRequest) -> dict[str, object]:
        options = dict(self._options)
        if request.temperature is not None:
            options["temperature"] = request.temperature
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens
        if request.stop is not None:
            options["stop"] = list(request.stop)
        return options


def _content(reply: Mapping[str, object]) -> str:
    message = reply.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ModelOutputError("ollama reply has no message content")
    return content


def _count(reply: Mapping[str, object], key: str) -> int:
    value = reply.get(key)
    return value if isinstance(value, int) and value >= 0 else 0
