import pytest

from vane_models.app.metered import MeteredChatModel
from vane_models.app.usage import InMemoryUsageRecorder
from vane_models.domain.chat import ChatRequest, Message, Role
from vane_models.domain.errors import ProviderUnavailableError
from vane_models.ports.chat import ChatModel
from vane_models.testing import ScriptedChatModel

REQUEST = ChatRequest([Message(Role.USER, "one two")])


def test_records_successful_calls() -> None:
    recorder = InMemoryUsageRecorder()
    model = MeteredChatModel(
        ScriptedChatModel(["a b c"], model="m", provider="p"), recorder, model="m", provider="p"
    )
    assert isinstance(model, ChatModel)
    assert model.complete(REQUEST).text == "a b c"
    (event,) = recorder.events()
    assert (event.provider, event.model) == ("p", "m")
    assert (event.usage.input_tokens, event.usage.output_tokens) == (2, 3)
    assert event.error is None


def test_records_failures_and_reraises() -> None:
    recorder = InMemoryUsageRecorder()
    ticks = iter([5.0, 5.5])
    model = MeteredChatModel(
        ScriptedChatModel([ProviderUnavailableError("down")]),
        recorder,
        model="m",
        provider="p",
        clock=lambda: next(ticks),
    )
    with pytest.raises(ProviderUnavailableError):
        model.complete(REQUEST)
    (event,) = recorder.events()
    assert event.error == "ProviderUnavailableError"
    assert event.usage.total_tokens == 0
    assert event.latency_ms == 500.0
    assert (event.provider, event.model) == ("p", "m")
