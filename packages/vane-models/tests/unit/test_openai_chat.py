import json

import httpx
import pytest

from vane_models.adapters.http import JsonHttp
from vane_models.adapters.openai_chat import OpenAICompatibleChatModel
from vane_models.domain.chat import ChatRequest, FinishReason, Message, Role
from vane_models.domain.errors import ModelOutputError

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}


class _Server:
    def __init__(self, reply: dict[str, object]) -> None:
        self.reply = reply
        self.bodies: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        self.bodies.append(json.loads(request.content))
        return httpx.Response(200, json=self.reply)


def _reply(content: str | None = "hello", finish: str = "stop") -> dict[str, object]:
    return {
        "model": "served-m",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish,
            }
        ],
        "usage": {"prompt_tokens": 9, "completion_tokens": 4, "total_tokens": 13},
    }


def _model(server: _Server, **kwargs: object) -> OpenAICompatibleChatModel:
    http = JsonHttp("http://srv/v1", timeout_seconds=5, transport=httpx.MockTransport(server))
    ticks = iter([1.0, 1.5])
    return OpenAICompatibleChatModel("m", http=http, clock=lambda: next(ticks), **kwargs)  # type: ignore[arg-type]


def _request(**kwargs: object) -> ChatRequest:
    return ChatRequest([Message(Role.USER, "hi")], **kwargs)  # type: ignore[arg-type]


def test_maps_text_usage_identity_and_latency() -> None:
    result = _model(_Server(_reply())).complete(_request())
    assert result.text == "hello"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (9, 4)
    assert (result.model, result.provider) == ("m", "openai_compatible")
    assert result.latency_ms == 500.0
    assert result.finish_reason is FinishReason.STOP


def test_sends_chat_completions_payload() -> None:
    server = _Server(_reply())
    _model(server).complete(_request(temperature=0.3, max_tokens=20, stop=["x"]))
    assert server.bodies[0] == {
        "model": "m",
        "messages": [{"role": "user", "content": "hi"}],
        "temperature": 0.3,
        "max_tokens": 20,
        "stop": ["x"],
    }


def test_max_tokens_field_name_is_configurable() -> None:
    server = _Server(_reply())
    _model(server, max_tokens_field="max_completion_tokens").complete(_request(max_tokens=5))
    assert server.bodies[0]["max_completion_tokens"] == 5
    assert "max_tokens" not in server.bodies[0]


def test_json_schema_uses_response_format() -> None:
    server = _Server(_reply('{"a": "x"}'))
    _model(server).complete(_request(json_schema=SCHEMA))
    assert server.bodies[0]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "response", "schema": SCHEMA, "strict": True},
    }


def test_strict_can_be_disabled() -> None:
    server = _Server(_reply('{"a": "x"}'))
    _model(server, strict_schema=False).complete(_request(json_schema=SCHEMA))
    assert server.bodies[0]["response_format"]["json_schema"]["strict"] is False  # type: ignore[index]


def test_schema_violation_is_a_model_output_error() -> None:
    with pytest.raises(ModelOutputError):
        _model(_Server(_reply("nope"))).complete(_request(json_schema=SCHEMA))


@pytest.mark.parametrize(
    ("finish", "expected"),
    [
        ("stop", FinishReason.STOP),
        ("length", FinishReason.LENGTH),
        ("content_filter", FinishReason.REFUSAL),
        ("tool_calls", FinishReason.OTHER),
    ],
)
def test_finish_reasons(finish: str, expected: FinishReason) -> None:
    assert _model(_Server(_reply(finish=finish))).complete(_request()).finish_reason is expected


def test_missing_usage_defaults_to_zero() -> None:
    reply = _reply()
    del reply["usage"]
    usage = _model(_Server(reply)).complete(_request()).usage
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)


@pytest.mark.parametrize(
    "reply",
    [{}, {"choices": []}, {"choices": [{}]}, _reply(content=None)],
)
def test_malformed_reply_is_a_model_output_error(reply: dict[str, object]) -> None:
    with pytest.raises(ModelOutputError):
        _model(_Server(reply)).complete(_request())
