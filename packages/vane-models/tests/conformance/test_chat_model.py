"""Every ChatModel implementation must pass this suite (substitutability)."""

from collections.abc import Callable
from dataclasses import dataclass

import anthropic
import httpx2
import jsonschema
import pytest

from vane_models.adapters.anthropic_chat import AnthropicChatModel
from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_chat import OllamaChatModel
from vane_models.adapters.openai_chat import OpenAICompatibleChatModel
from vane_models.app.metered import MeteredChatModel
from vane_models.app.retry import RetryingChatModel, RetryPolicy
from vane_models.app.swap import SwappableChatModel
from vane_models.app.usage import InMemoryUsageRecorder
from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Message, Role
from vane_models.domain.errors import ProviderRequestError, ProviderUnavailableError
from vane_models.ports.chat import ChatModel
from vane_models.testing import (
    FakeAnthropicClient,
    FakeMode,
    ScriptedChatModel,
    fake_ollama_transport,
    fake_openai_transport,
    sample_instance,
)

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}
_URL = "https://api.example.com/v1/messages"
_NO_SLEEP = RetryPolicy(max_attempts=2, base_delay_seconds=0.0, max_delay_seconds=0.0)


@dataclass(frozen=True)
class Harness:
    """Builds one implementation in each of the three situations the suite needs."""

    make: Callable[[FakeMode], ChatModel]


def _scripted(mode: FakeMode) -> ChatModel:
    errors = {"down": ProviderUnavailableError("down"), "reject": ProviderRequestError("no")}
    if mode in errors:
        return ScriptedChatModel([errors[mode]])
    return ScriptedChatModel(
        responder=lambda r: (
            str(sample_instance(r.json_schema)) if r.json_schema is None else _json(r)
        )
        if r.json_schema is not None
        else "pong"
    )


def _json(request: ChatRequest) -> str:
    import json

    return json.dumps(sample_instance(request.json_schema or {}))


def _ollama_fake(mode: FakeMode) -> ChatModel:
    http = JsonHttp("http://fake", timeout_seconds=5, transport=fake_ollama_transport(mode))
    return OllamaChatModel("test-model", http=http)


def _openai_fake(mode: FakeMode) -> ChatModel:
    http = JsonHttp("http://fake/v1", timeout_seconds=5, transport=fake_openai_transport(mode))
    return OpenAICompatibleChatModel("test-model", http=http)


def _anthropic_fake(mode: FakeMode) -> ChatModel:
    request = httpx2.Request("POST", _URL)
    errors: dict[str, Exception | None] = {
        "ok": None,
        "down": anthropic.APIConnectionError(request=request),
        "reject": anthropic.BadRequestError(
            "bad", response=httpx2.Response(400, json={}, request=request), body=None
        ),
    }
    return AnthropicChatModel("test-model", client=FakeAnthropicClient(error=errors[mode]))


def _retrying(mode: FakeMode) -> ChatModel:
    return RetryingChatModel(_ollama_fake(mode), _NO_SLEEP, sleep=lambda _: None, rng=lambda: 0.0)


def _metered(mode: FakeMode) -> ChatModel:
    return MeteredChatModel(
        _openai_fake(mode), InMemoryUsageRecorder(), model="test-model", provider="openai_compatible"
    )


def _swappable(mode: FakeMode) -> ChatModel:
    return SwappableChatModel(_anthropic_fake(mode))


_FAKES: dict[str, Callable[[FakeMode], ChatModel]] = {
    "scripted": _scripted,
    "ollama-fake-http": _ollama_fake,
    "openai-compatible-fake-http": _openai_fake,
    "anthropic-fake-client": _anthropic_fake,
    "retrying-decorator": _retrying,
    "metered-decorator": _metered,
    "swappable-holder": _swappable,
}


def _real_ollama(url: str, model: str, *, openai: bool) -> Harness:
    def make(mode: FakeMode) -> ChatModel:
        base = {"ok": url, "reject": url, "down": "http://127.0.0.1:9"}[mode]
        name = "no-such-model:0b" if mode == "reject" else model
        if openai:
            http = JsonHttp(base + "/v1", timeout_seconds=120)
            return OpenAICompatibleChatModel(name, http=http, strict_schema=False)
        return OllamaChatModel(name, http=JsonHttp(base, timeout_seconds=120))

    return Harness(make)


@pytest.fixture(
    params=[
        *_FAKES,
        pytest.param("ollama-real", marks=pytest.mark.ollama),
        pytest.param("openai-compatible-real-ollama-v1", marks=pytest.mark.ollama),
    ]
)
def harness(request: pytest.FixtureRequest) -> Harness:
    name: str = request.param
    if name in _FAKES:
        return Harness(_FAKES[name])
    request.getfixturevalue("ollama_models")
    model: str = request.getfixturevalue("ollama_chat_model")
    request.getfixturevalue("require_ollama_model")(model)
    return _real_ollama(request.getfixturevalue("ollama_url"), model, openai="openai" in name)


def _ask(prompt: str, **kwargs: object) -> ChatRequest:
    return ChatRequest(
        [Message(Role.SYSTEM, "Be brief."), Message(Role.USER, prompt)],
        temperature=0.0,
        max_tokens=64,
        **kwargs,  # type: ignore[arg-type]
    )


def test_returns_non_empty_text(harness: Harness) -> None:
    result = harness.make("ok").complete(_ask("Reply with the single word: pong"))
    assert isinstance(result, ChatResult)
    assert result.text.strip()
    assert result.provider
    assert result.model
    assert isinstance(result.finish_reason, FinishReason)


def test_honours_json_schema(harness: Harness) -> None:
    request = _ask("Answer in JSON. What is 2 + 2?", json_schema=SCHEMA)
    result = harness.make("ok").complete(request)
    import json

    jsonschema.validate(json.loads(result.text), SCHEMA)


def test_reports_non_negative_usage_and_latency(harness: Harness) -> None:
    result = harness.make("ok").complete(_ask("Say hello"))
    assert result.usage.input_tokens >= 0
    assert result.usage.output_tokens >= 0
    assert result.latency_ms >= 0.0


def test_is_a_chat_model(harness: Harness) -> None:
    assert isinstance(harness.make("ok"), ChatModel)


def test_connection_failure_is_provider_unavailable(harness: Harness) -> None:
    with pytest.raises(ProviderUnavailableError):
        harness.make("down").complete(_ask("hello"))


def test_client_error_is_provider_request_error(harness: Harness) -> None:
    with pytest.raises(ProviderRequestError):
        harness.make("reject").complete(_ask("hello"))
