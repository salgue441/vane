import pytest

from vane_models.domain.chat import (
    ChatRequest,
    ChatResult,
    FinishReason,
    Message,
    Role,
    Usage,
)


def test_roles_are_strings() -> None:
    assert Role.SYSTEM == "system"
    assert Role.USER == "user"
    assert Role.ASSISTANT == "assistant"


def test_request_defaults_and_tuple_messages() -> None:
    request = ChatRequest([Message(Role.USER, "hi")])
    assert request.messages == (Message(Role.USER, "hi"),)
    assert request.temperature is None
    assert request.max_tokens is None
    assert request.json_schema is None
    assert request.stop is None


def test_request_normalises_stop_to_tuple() -> None:
    request = ChatRequest([Message(Role.USER, "hi")], stop=["a", "b"])
    assert request.stop == ("a", "b")


def test_request_requires_messages() -> None:
    with pytest.raises(ValueError, match="at least one message"):
        ChatRequest([])


@pytest.mark.parametrize("kwargs", [{"max_tokens": 0}, {"temperature": -0.1}])
def test_request_rejects_bad_sampling(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="must be"):
        ChatRequest([Message(Role.USER, "hi")], **kwargs)  # type: ignore[arg-type]


def test_request_is_frozen() -> None:
    request = ChatRequest([Message(Role.USER, "hi")])
    with pytest.raises(AttributeError):
        request.temperature = 1.0  # type: ignore[misc]


def test_usage_total_and_validation() -> None:
    assert Usage(3, 4).total_tokens == 7
    with pytest.raises(ValueError, match="non-negative"):
        Usage(-1, 0)


def test_result_holds_fields() -> None:
    result = ChatResult("ok", Usage(1, 2), "m", "p", 12.5, FinishReason.STOP)
    assert result.finish_reason is FinishReason.STOP
    assert result.latency_ms == 12.5
