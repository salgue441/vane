"""Chat adapter for servers exposing the Chat Completions wire format."""

import time
from collections.abc import Callable, Mapping

from vane_models.adapters.http import JsonHttp
from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Usage
from vane_models.domain.errors import ModelOutputError
from vane_models.domain.structured import check_json_output

PROVIDER = "openai_compatible"
_FINISH_REASONS = {
    "stop": FinishReason.STOP,
    "length": FinishReason.LENGTH,
    "content_filter": FinishReason.REFUSAL,
}


class OpenAICompatibleChatModel:
    """``ChatModel`` over ``POST {base_url}/chat/completions``.

    The base URL carries the version prefix (for example ``http://host:11434/v1``).
    """

    def __init__(
        self,
        model: str,
        *,
        http: JsonHttp,
        max_tokens_field: str = "max_tokens",
        strict_schema: bool = True,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Create the adapter.

        Args:
            model: Model name, always supplied by configuration.
            http: Client bound to the base URL, carrying any credentials.
            max_tokens_field: Name of the token cap field; some servers expect
                ``max_completion_tokens``.
            strict_schema: Value of ``strict`` in the ``json_schema`` response format.
            clock: Monotonic clock in seconds, used to measure latency.

        """
        self._model = model
        self._http = http
        self._max_tokens_field = max_tokens_field
        self._strict = strict_schema
        self._clock = clock

    def complete(self, request: ChatRequest) -> ChatResult:
        """Run one chat completion."""
        started = self._clock()
        reply = self._http.post("/chat/completions", self._payload(request))
        latency_ms = (self._clock() - started) * 1000.0
        choice = _first_choice(reply)
        text = _content(choice)
        if request.json_schema is not None:
            check_json_output(text, request.json_schema)
        return ChatResult(
            text=text,
            usage=_usage(reply),
            model=self._model,
            provider=PROVIDER,
            latency_ms=latency_ms,
            finish_reason=_FINISH_REASONS.get(str(choice.get("finish_reason")), FinishReason.OTHER),
        )

    def _payload(self, request: ChatRequest) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": self._model,
            "messages": [{"role": m.role.value, "content": m.content} for m in request.messages],
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload[self._max_tokens_field] = request.max_tokens
        if request.stop is not None:
            payload["stop"] = list(request.stop)
        if request.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "schema": dict(request.json_schema),
                    "strict": self._strict,
                },
            }
        return payload


def _first_choice(reply: Mapping[str, object]) -> Mapping[str, object]:
    choices = reply.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ModelOutputError("reply has no choices")
    return choices[0]


def _content(choice: Mapping[str, object]) -> str:
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ModelOutputError("reply has no message content")
    return content


def _usage(reply: Mapping[str, object]) -> Usage:
    usage = reply.get("usage")
    fields = usage if isinstance(usage, dict) else {}
    return Usage(_count(fields, "prompt_tokens"), _count(fields, "completion_tokens"))


def _count(fields: Mapping[str, object], key: str) -> int:
    value = fields.get(key)
    return value if isinstance(value, int) and value >= 0 else 0
