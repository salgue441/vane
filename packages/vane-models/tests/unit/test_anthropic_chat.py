import httpx2
import anthropic
import pytest

from vane_models.adapters.anthropic_chat import AnthropicChatModel
from vane_models.domain.chat import ChatRequest, FinishReason, Message, Role
from vane_models.domain.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)
from vane_models.testing import FakeAnthropicClient

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}
_URL = "https://api.example.com/v1/messages"


def _response(status: int, headers: dict[str, str] | None = None) -> httpx2.Response:
    return httpx2.Response(
        status, headers=headers, json={}, request=httpx2.Request("POST", _URL)
    )


def _request(**kwargs: object) -> ChatRequest:
    return ChatRequest([Message(Role.USER, "hi")], **kwargs)  # type: ignore[arg-type]


def test_maps_text_usage_and_identity() -> None:
    client = FakeAnthropicClient("hello")
    result = AnthropicChatModel("test-model", client=client).complete(_request())
    assert result.text == "hello"
    assert (result.usage.input_tokens, result.usage.output_tokens) == (5, 3)
    assert (result.model, result.provider) == ("test-model", "anthropic")
    assert result.finish_reason is FinishReason.STOP
    assert result.latency_ms >= 0.0


def test_system_messages_become_the_system_parameter() -> None:
    client = FakeAnthropicClient()
    request = ChatRequest(
        [
            Message(Role.SYSTEM, "rule one"),
            Message(Role.USER, "hi"),
            Message(Role.SYSTEM, "rule two"),
            Message(Role.ASSISTANT, "hello"),
        ]
    )
    AnthropicChatModel("test-model", client=client).complete(request)
    call = client.calls[0]
    assert call["system"] == "rule one\n\nrule two"
    assert call["messages"] == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]


def test_omits_system_when_there_is_none() -> None:
    client = FakeAnthropicClient()
    AnthropicChatModel("test-model", client=client).complete(_request())
    assert "system" not in client.calls[0]


def test_max_tokens_defaults_and_sampling_parameters() -> None:
    client = FakeAnthropicClient()
    model = AnthropicChatModel("test-model", client=client, default_max_tokens=77)
    model.complete(_request())
    model.complete(_request(max_tokens=5, temperature=0.4, stop=["END"]))
    assert client.calls[0]["max_tokens"] == 77
    assert "temperature" not in client.calls[0]
    assert client.calls[1]["max_tokens"] == 5
    assert client.calls[1]["temperature"] == 0.4
    assert client.calls[1]["stop_sequences"] == ["END"]


def test_json_schema_uses_structured_outputs() -> None:
    client = FakeAnthropicClient()
    result = AnthropicChatModel("test-model", client=client).complete(_request(json_schema=SCHEMA))
    assert client.calls[0]["output_config"] == {
        "format": {"type": "json_schema", "schema": SCHEMA}
    }
    assert result.text == '{"answer": "ok"}'


def test_schema_violation_is_a_model_output_error() -> None:
    client = FakeAnthropicClient()
    client.stop_reason = "refusal"
    client.text = "I cannot help"
    client.reply = lambda _: client_message("I cannot help", "refusal")  # type: ignore[method-assign]
    with pytest.raises(ModelOutputError):
        AnthropicChatModel("test-model", client=client).complete(_request(json_schema=SCHEMA))


def client_message(text: str, stop_reason: str):  # type: ignore[no-untyped-def]
    from vane_models.testing import FakeAnthropicMessage, FakeTextBlock, FakeUsage

    return FakeAnthropicMessage([FakeTextBlock(text)], FakeUsage(1, 1), stop_reason=stop_reason)


@pytest.mark.parametrize(
    ("stop_reason", "expected"),
    [
        ("end_turn", FinishReason.STOP),
        ("stop_sequence", FinishReason.STOP),
        ("max_tokens", FinishReason.LENGTH),
        ("model_context_window_exceeded", FinishReason.LENGTH),
        ("refusal", FinishReason.REFUSAL),
        ("tool_use", FinishReason.OTHER),
        (None, FinishReason.OTHER),
    ],
)
def test_stop_reasons(stop_reason: str | None, expected: FinishReason) -> None:
    client = FakeAnthropicClient()
    client.stop_reason = stop_reason
    result = AnthropicChatModel("test-model", client=client).complete(_request())
    assert result.finish_reason is expected


def _raising(error: Exception) -> AnthropicChatModel:
    return AnthropicChatModel("test-model", client=FakeAnthropicClient(error=error))


def test_connection_failure_is_unavailable() -> None:
    error = anthropic.APIConnectionError(request=httpx2.Request("POST", _URL))
    with pytest.raises(ProviderUnavailableError):
        _raising(error).complete(_request())


def test_timeout_is_a_model_timeout() -> None:
    with pytest.raises(ModelTimeoutError):
        _raising(anthropic.APITimeoutError(httpx2.Request("POST", _URL))).complete(_request())


def test_rate_limit_carries_retry_after() -> None:
    error = anthropic.RateLimitError(
        "slow", response=_response(429, {"retry-after": "3"}), body=None
    )
    with pytest.raises(ProviderRateLimitedError) as info:
        _raising(error).complete(_request())
    assert info.value.retry_after == 3.0


def test_rate_limit_without_header() -> None:
    error = anthropic.RateLimitError("slow", response=_response(429), body=None)
    with pytest.raises(ProviderRateLimitedError) as info:
        _raising(error).complete(_request())
    assert info.value.retry_after is None


@pytest.mark.parametrize("status", [500, 529])
def test_server_errors_are_unavailable(status: int) -> None:
    error = anthropic.InternalServerError("boom", response=_response(status), body=None)
    with pytest.raises(ProviderUnavailableError):
        _raising(error).complete(_request())


def test_client_errors_are_request_errors() -> None:
    error = anthropic.BadRequestError("bad", response=_response(400), body=None)
    with pytest.raises(ProviderRequestError) as info:
        _raising(error).complete(_request())
    assert info.value.status_code == 400


def test_other_sdk_errors_are_output_errors() -> None:
    error = anthropic.APIError("odd", httpx2.Request("POST", _URL), body=None)
    with pytest.raises(ModelOutputError):
        _raising(error).complete(_request())
