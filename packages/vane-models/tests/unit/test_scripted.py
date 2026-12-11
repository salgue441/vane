import pytest

from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Message, Role, Usage
from vane_models.domain.errors import ProviderUnavailableError
from vane_models.ports.chat import ChatModel
from vane_models.testing import ScriptedChatModel


def _request(text: str = "hi") -> ChatRequest:
    return ChatRequest([Message(Role.USER, text)])


def test_returns_queued_responses_in_order_and_records_requests() -> None:
    model = ScriptedChatModel(["one", "two"])
    assert isinstance(model, ChatModel)
    assert model.complete(_request("a")).text == "one"
    assert model.complete(_request("b")).text == "two"
    assert [r.messages[0].content for r in model.requests] == ["a", "b"]


def test_text_responses_report_usage_and_identity() -> None:
    result = ScriptedChatModel(["x y z"], model="m").complete(_request("a b"))
    assert result.usage == Usage(2, 3)
    assert (result.model, result.provider) == ("m", "scripted")
    assert result.finish_reason is FinishReason.STOP


def test_full_results_are_returned_unchanged() -> None:
    canned = ChatResult("t", Usage(1, 1), "m", "p", 1.0, FinishReason.LENGTH)
    assert ScriptedChatModel([canned]).complete(_request()) is canned


def test_exceptions_in_the_script_are_raised() -> None:
    model = ScriptedChatModel([ProviderUnavailableError("down"), "ok"])
    with pytest.raises(ProviderUnavailableError):
        model.complete(_request())
    assert model.complete(_request()).text == "ok"


def test_responder_computes_the_reply() -> None:
    model = ScriptedChatModel(responder=lambda r: r.messages[-1].content.upper())
    assert model.complete(_request("abc")).text == "ABC"


def test_queue_adds_more_responses() -> None:
    model = ScriptedChatModel()
    model.queue("later")
    assert model.complete(_request()).text == "later"


def test_exhausted_script_is_a_loud_error() -> None:
    with pytest.raises(LookupError, match="exhausted"):
        ScriptedChatModel().complete(_request())
