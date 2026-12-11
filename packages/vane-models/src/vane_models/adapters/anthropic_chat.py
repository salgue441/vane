"""Chat adapter over the official ``anthropic`` SDK (Messages API).

The system prompt is the top-level ``system`` parameter, not a message. A JSON
schema is sent as structured outputs, ``output_config={"format": {"type":
"json_schema", "schema": ...}}``, which constrains decoding. The API key is read
only from the environment and never logged.
"""

import time
from collections.abc import Callable, Mapping
from typing import Any, Protocol, cast

import anthropic

from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Role, Usage
from vane_models.domain.errors import (
    ModelError,
    ModelOutputError,
    ModelTimeoutError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)
from vane_models.domain.structured import check_json_output

PROVIDER = "anthropic"
API_KEY_ENV = "ANTHROPIC_API_KEY"
DEFAULT_MAX_TOKENS = 1024
_SERVER_ERROR = 500
_FINISH_REASONS = {
    "end_turn": FinishReason.STOP,
    "stop_sequence": FinishReason.STOP,
    "max_tokens": FinishReason.LENGTH,
    "model_context_window_exceeded": FinishReason.LENGTH,
    "refusal": FinishReason.REFUSAL,
}


class _Messages(Protocol):
    def create(self, **kwargs: Any) -> Any: ...  # noqa: ANN401 - mirrors the SDK's open signature


class MessagesClient(Protocol):
    """The slice of ``anthropic.Anthropic`` this adapter uses."""

    @property
    def messages(self) -> _Messages:
        """The Messages resource."""
        ...


def create_client(
    env: Mapping[str, str], *, timeout_seconds: float, base_url: str | None = None
) -> MessagesClient:
    """Build an SDK client from the environment, with SDK retries disabled.

    Retrying is a decorator concern, so the SDK is told not to retry itself.

    Raises:
        ValueError: ``ANTHROPIC_API_KEY`` is not set.

    """
    api_key = env.get(API_KEY_ENV)
    if not api_key:
        raise ValueError(f"{API_KEY_ENV} is not set")
    client = anthropic.Anthropic(
        api_key=api_key, timeout=timeout_seconds, max_retries=0, base_url=base_url
    )
    # The SDK's overloaded ``create`` cannot be expressed by the structural protocol.
    return cast("MessagesClient", client)


class AnthropicChatModel:
    """``ChatModel`` over ``client.messages.create``."""

    def __init__(
        self,
        model: str,
        *,
        client: MessagesClient,
        default_max_tokens: int = DEFAULT_MAX_TOKENS,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Create the adapter.

        Args:
            model: Model id, always supplied by configuration.
            client: An ``anthropic.Anthropic`` (or a fake in tests).
            default_max_tokens: The API requires a cap; used when the request has none.
            clock: Monotonic clock in seconds, used to measure latency.

        """
        self._model = model
        self._client = client
        self._default_max_tokens = default_max_tokens
        self._clock = clock

    def complete(self, request: ChatRequest) -> ChatResult:
        """Run one Messages API call."""
        started = self._clock()
        try:
            reply = self._client.messages.create(**self._arguments(request))
        except anthropic.APIError as error:
            raise _translate(error) from error
        latency_ms = (self._clock() - started) * 1000.0
        text = "".join(block.text for block in reply.content if block.type == "text")
        if request.json_schema is not None:
            check_json_output(text, request.json_schema)
        usage = Usage(reply.usage.input_tokens, reply.usage.output_tokens)
        reason = _FINISH_REASONS.get(str(reply.stop_reason), FinishReason.OTHER)
        return ChatResult(text, usage, self._model, PROVIDER, latency_ms, reason)

    def _arguments(self, request: ChatRequest) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "model": self._model,
            "max_tokens": request.max_tokens or self._default_max_tokens,
            "messages": [
                {"role": m.role.value, "content": m.content}
                for m in request.messages
                if m.role is not Role.SYSTEM
            ],
        }
        system = "\n\n".join(m.content for m in request.messages if m.role is Role.SYSTEM)
        if system:
            arguments["system"] = system
        if request.temperature is not None:
            arguments["temperature"] = request.temperature
        if request.stop is not None:
            arguments["stop_sequences"] = list(request.stop)
        if request.json_schema is not None:
            arguments["output_config"] = {
                "format": {"type": "json_schema", "schema": dict(request.json_schema)}
            }
        return arguments


def _translate(error: anthropic.APIError) -> ModelError:
    if isinstance(error, anthropic.APITimeoutError):
        return ModelTimeoutError("the provider did not answer in time")
    if isinstance(error, anthropic.APIConnectionError):
        return ProviderUnavailableError("cannot reach the provider")
    if isinstance(error, anthropic.APIStatusError):
        return _translate_status(error)
    return ModelOutputError("the SDK could not interpret the provider reply")


def _translate_status(error: anthropic.APIStatusError) -> ModelError:
    status = error.status_code
    message = f"provider answered {status}"
    if isinstance(error, anthropic.RateLimitError):
        return ProviderRateLimitedError(message, retry_after=_retry_after(error))
    if status >= _SERVER_ERROR:
        return ProviderUnavailableError(message)
    return ProviderRequestError(message, status_code=status)


def _retry_after(error: anthropic.APIStatusError) -> float | None:
    try:
        return float(error.response.headers["retry-after"])
    except (KeyError, ValueError):
        return None
