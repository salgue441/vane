from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from vane_models.app.registry import ProviderRegistry, UnknownProviderError, models_settings_for
from vane_models.app.settings import ModelSection, ModelsSettings
from vane_models.ports.chat import ChatModel
from vane_models.testing import ScriptedChatModel


def _chat(section: ModelSection, _env: Mapping[str, str]) -> ChatModel:
    return ScriptedChatModel(model=section.model)


def _registry() -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register_chat("alpha", _chat)
    registry.register_embedder("emb", lambda _s, _e: _EMB)  # type: ignore[arg-type,return-value]
    return registry


_EMB = object()


def _settings(chat: str = "alpha", embedder: str = "emb") -> dict[str, object]:
    return {
        "chat": {"provider": chat, "model": "m"},
        "embedder": {"provider": embedder, "model": "e"},
    }


def test_creates_through_the_registered_factory() -> None:
    section = ModelSection(provider="alpha", model="m")
    model = _registry().create_chat(section, {})
    assert isinstance(model, ScriptedChatModel)


def test_factories_receive_the_section_and_environment() -> None:
    seen: list[tuple[ModelSection, Mapping[str, str]]] = []

    def spy(section: ModelSection, env: Mapping[str, str]) -> ChatModel:
        seen.append((section, env))
        return ScriptedChatModel()

    registry = ProviderRegistry()
    registry.register_chat("spy", spy)
    section = ModelSection(provider="spy", model="m")
    registry.create_chat(section, {"K": "v"})
    assert seen == [(section, {"K": "v"})]


def test_names_are_listed_sorted_per_kind() -> None:
    registry = _registry()
    registry.register_chat("aardvark", _chat)
    assert registry.chat_names() == ["aardvark", "alpha"]
    assert registry.embedder_names() == ["emb"]
    assert registry.classifier_names() == []
    assert registry.detector_names() == []


def test_duplicate_registration_is_rejected() -> None:
    with pytest.raises(ValueError, match="already registered"):
        _registry().register_chat("alpha", _chat)


def test_unknown_provider_lists_the_registered_names() -> None:
    with pytest.raises(UnknownProviderError, match=r"chat provider 'nope'.*\['alpha'\]"):
        _registry().create_chat(ModelSection(provider="nope", model="m"), {})


def test_check_accepts_known_providers() -> None:
    _registry().check(ModelsSettings.model_validate(_settings()))


def test_check_names_the_offending_section() -> None:
    with pytest.raises(UnknownProviderError, match="embedder provider 'zzz'"):
        _registry().check(ModelsSettings.model_validate(_settings(embedder="zzz")))


def test_registry_bound_settings_fail_at_load_time_with_the_names() -> None:
    model = models_settings_for(_registry())
    assert model.model_validate(_settings()).chat.provider == "alpha"
    with pytest.raises(ValidationError, match=r"unknown chat provider 'bad'.*\['alpha'\]"):
        model.model_validate(_settings(chat="bad"))


def test_optional_sections_are_checked_when_present() -> None:
    registry = _registry()
    model = models_settings_for(registry)
    with pytest.raises(ValidationError, match="classifier provider 'x'"):
        model.model_validate(_settings() | {"classifier": {"provider": "x"}})
    registry.register_classifier("rules", lambda _s, _e, _emb: None)  # type: ignore[arg-type,return-value]
    registry.register_detector("det", lambda _s, _e: None)  # type: ignore[arg-type,return-value]
    parsed = model.model_validate(
        _settings() | {"classifier": {"provider": "rules"}, "anomaly": {"provider": "det"}}
    )
    assert parsed.anomaly is not None
