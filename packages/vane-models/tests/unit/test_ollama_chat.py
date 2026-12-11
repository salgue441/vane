import json

import httpx
import pytest

from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_chat import OllamaChatModel
from vane_models.domain.chat import ChatRequest, FinishReason, Message, Role
from vane_models.domain.errors import ModelOutputError

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}


class _Server:
    def __init__(self, reply: dict[str, object]) -> None:
        self.reply = reply
        self.bodies: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        self.bodies.append(json.loads(request.content))
        return httpx.Response(200, json=self.reply)


def _reply(content: str = "hello", **extra: object) -> dict[str, object]:
    return {
        "model": "m",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "done_reason": "stop",
        "prompt_eval_count": 11,
        "eval_count": 7,
        **extra,
    }


def _model(server: _Server, **kwargs: object) -> OllamaChatModel:
    http = JsonHttp("http://ollama:11434", timeout_seconds=5, transport=httpx.MockTransport(server))
    ticks = iter([10.0, 10.25])
    return OllamaChatModel("m", http=http, clock=lambda: next(ticks), **kwargs)  # type: ignore[arg-type]


def _request(**kwargs: object) -> ChatRequest:
    return ChatRequest(
        [Message(Role.SYSTEM, "be brief"), Message(Role.USER, "hi")],
        **kwargs,  # type: ignore[arg-type]
    )


def test_maps_text_usage_identity_and_latency() -> None:
    result = _model(_Server(_reply())).complete(_request())
    assert result.text == "hello"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (11, 7)
    assert (result.model, result.provider) == ("m", "ollama")
    assert result.latency_ms == 250.0
    assert result.finish_reason is FinishReason.STOP


def test_sends_messages_without_streaming() -> None:
    server = _Server(_reply())
    _model(server).complete(_request())
    body = server.bodies[0]
    assert body["model"] == "m"
    assert body["stream"] is False
    assert body["messages"] == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "hi"},
    ]
    assert "format" not in body


def test_sampling_parameters_go_into_options() -> None:
    server = _Server(_reply())
    _model(server).complete(_request(temperature=0.2, max_tokens=50, stop=["END"]))
    assert server.bodies[0]["options"] == {"temperature": 0.2, "num_predict": 50, "stop": ["END"]}


def test_configured_options_are_merged_and_request_wins() -> None:
    server = _Server(_reply())
    _model(server, options={"num_ctx": 4096, "temperature": 0.9}).complete(
        _request(temperature=0.1)
    )
    assert server.bodies[0]["options"] == {"num_ctx": 4096, "temperature": 0.1}


def test_json_schema_uses_the_format_field() -> None:
    server = _Server(_reply('{"a": "x"}'))
    result = _model(server).complete(_request(json_schema=SCHEMA))
    assert server.bodies[0]["format"] == SCHEMA
    assert result.text == '{"a": "x"}'


def test_schema_violation_is_a_model_output_error() -> None:
    with pytest.raises(ModelOutputError):
        _model(_Server(_reply("plain text"))).complete(_request(json_schema=SCHEMA))


def test_length_finish_reason() -> None:
    result = _model(_Server(_reply(done_reason="length"))).complete(_request())
    assert result.finish_reason is FinishReason.LENGTH


def test_unknown_finish_reason_is_other() -> None:
    result = _model(_Server(_reply(done_reason="load"))).complete(_request())
    assert result.finish_reason is FinishReason.OTHER


def test_missing_counts_default_to_zero() -> None:
    reply = _reply()
    del reply["prompt_eval_count"], reply["eval_count"]
    result = _model(_Server(reply)).complete(_request())
    assert (result.usage.input_tokens, result.usage.output_tokens) == (0, 0)


@pytest.mark.parametrize("reply", [{}, {"message": "x"}, {"message": {"content": 3}}])
def test_malformed_reply_is_a_model_output_error(reply: dict[str, object]) -> None:
    with pytest.raises(ModelOutputError):
        _model(_Server(reply)).complete(_request())
