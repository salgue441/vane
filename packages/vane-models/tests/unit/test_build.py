from collections.abc import Mapping
from decimal import Decimal

import pytest

from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_models.adapters.rules_classifier import RulesClassifier
from vane_models.app.build import (
    build_chat_model,
    build_classifier,
    build_detector,
    build_embedder,
)
from vane_models.app.registry import ProviderRegistry
from vane_models.app.retry import RetryRuntime
from vane_models.app.settings import ModelSection, ModelsSettings
from vane_models.app.usage import InMemoryUsageRecorder
from vane_models.domain.chat import ChatRequest, ChatResult, FinishReason, Message, Role, Usage
from vane_models.domain.errors import ProviderUnavailableError
from vane_models.ports.chat import ChatModel
from vane_models.testing import ScriptedChatModel

REQUEST = ChatRequest([Message(Role.USER, "hi")])


class ToyChat:
    """A provider defined entirely inside this test."""

    def __init__(self, model: str, greeting: str) -> None:
        self._model = model
        self._greeting = greeting

    def complete(self, _request: ChatRequest) -> ChatResult:
        return ChatResult(
            self._greeting, Usage(1000, 500), self._model, "toy", 1.0, FinishReason.STOP
        )


def _toy_factory(section: ModelSection, env: Mapping[str, str]) -> ChatModel:
    return ToyChat(section.model, str(section.options.get("greeting", env.get("GREETING", "hi"))))


def _settings(**extra: object) -> ModelsSettings:
    base: dict[str, object] = {
        "chat": {"provider": "toy", "model": "toy-1", "options": {"greeting": "hello"}},
        "embedder": {"provider": "emb", "model": "e"},
    }
    return ModelsSettings.model_validate(base | extra)


def _registry() -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register_chat("toy", _toy_factory)
    registry.register_embedder("emb", lambda _s, _e: HashingEmbedder(8))
    registry.register_classifier(
        "rules", lambda s, _e, _emb: RulesClassifier([], default_label=s.model or "d")
    )
    registry.register_detector("zscore", lambda _s, _e: RobustZScoreDetector())
    return registry


def test_a_provider_registered_by_the_caller_is_selected_by_configuration() -> None:
    model = build_chat_model(_settings(), _registry(), {})
    assert model.complete(REQUEST).text == "hello"


def test_factories_see_the_environment() -> None:
    settings = _settings(chat={"provider": "toy", "model": "t"})
    assert (
        build_chat_model(settings, _registry(), {"GREETING": "env"}).complete(REQUEST).text == "env"
    )


def test_calls_are_metered_and_priced_when_a_recorder_is_given() -> None:
    recorder = InMemoryUsageRecorder()
    settings = _settings(prices={"toy/toy-1": {"input_per_mtok": 2, "output_per_mtok": 4}})
    build_chat_model(settings, _registry(), {}, recorder=recorder).complete(REQUEST)
    totals = recorder.totals()
    assert (totals.calls, totals.input_tokens, totals.output_tokens) == (1, 1000, 500)
    assert totals.cost == Decimal("0.004")


def test_unlisted_models_cost_zero() -> None:
    recorder = InMemoryUsageRecorder()
    build_chat_model(_settings(), _registry(), {}, recorder=recorder).complete(REQUEST)
    assert recorder.totals().cost == 0


def test_retry_settings_apply() -> None:
    registry = ProviderRegistry()
    scripted = ScriptedChatModel(
        [ProviderUnavailableError("x"), ProviderUnavailableError("y"), "ok"]
    )
    registry.register_chat("toy", lambda _s, _e: scripted)
    delays: list[float] = []
    settings = _settings(retry={"max_attempts": 3, "base_delay_seconds": 1, "max_delay_seconds": 5})
    model = build_chat_model(
        settings, registry, {}, runtime=RetryRuntime(delays.append, lambda: 1.0)
    )
    assert model.complete(REQUEST).text == "ok"
    assert delays == [1.0, 2.0]


def test_failed_calls_are_metered_once_per_attempt() -> None:
    registry = ProviderRegistry()
    scripted = ScriptedChatModel([ProviderUnavailableError("x"), "ok"])
    registry.register_chat("toy", lambda _s, _e: scripted)
    recorder = InMemoryUsageRecorder()
    build_chat_model(
        _settings(),
        registry,
        {},
        recorder=recorder,
        runtime=RetryRuntime(lambda _: None, lambda: 0.0),
    ).complete(REQUEST)
    assert [e.error for e in recorder.events()] == ["ProviderUnavailableError", None]


def test_unknown_provider_fails_with_the_registered_names() -> None:
    settings = _settings(chat={"provider": "nope", "model": "m"})
    with pytest.raises(ValueError, match=r"nope.*\['toy'\]"):
        build_chat_model(settings, _registry(), {})


def test_build_embedder_retries_and_builds() -> None:
    embedder = build_embedder(_settings(), _registry(), {})
    assert embedder.dimension == 8
    assert len(embedder.embed(["a"])) == 1


def test_build_classifier_uses_the_embedder_and_requires_a_section() -> None:
    registry = _registry()
    embedder = build_embedder(_settings(), registry, {})
    with pytest.raises(ValueError, match="classifier"):
        build_classifier(_settings(), registry, {}, embedder)
    settings = _settings(classifier={"provider": "rules", "model": "fallback"})
    assert build_classifier(settings, registry, {}, embedder).classify("x").label == "fallback"


def test_build_detector_requires_a_section() -> None:
    registry = _registry()
    with pytest.raises(ValueError, match="anomaly"):
        build_detector(_settings(), registry, {})
    settings = _settings(anomaly={"provider": "zscore"})
    assert build_detector(settings, registry, {}).score([]) == []
