from pathlib import Path

import pytest
from pydantic import ValidationError

from vane_agent.app.settings import AgentSettings
from vane_config.adapters.yaml_file import YamlFileSource

REPO = Path(__file__).resolve().parents[4]
MODELS = {
    "chat": {"provider": "scripted", "model": "m"},
    "embedder": {"provider": "hashing", "model": "m"},
}


def shipped() -> AgentSettings:
    return AgentSettings.model_validate(
        YamlFileSource(REPO / "config" / "analytics-agent.yaml").read()
    )


def test_the_shipped_settings_run_on_a_local_ollama() -> None:
    settings = shipped()

    assert settings.models.chat.provider == "ollama"
    assert settings.models.embedder.provider == "ollama"
    assert settings.models.chat.base_url is None
    assert settings.generation.max_attempts == 3


def test_only_the_models_have_to_be_configured() -> None:
    settings = AgentSettings.model_validate({"models": MODELS})

    assert 0 < settings.query.default_limit <= settings.query.max_limit
    assert settings.screen.injection_patterns


@pytest.mark.parametrize(
    "broken",
    [
        {"generation": {"max_attempts": 0}},
        {"generation": {"max_attempts": 50}},
        {"query": {"default_limit": 10, "max_limit": 5}},
        {"query": {"timeout_seconds": 0}},
        {"retrieval": {"top_k": 0}},
        {"screen": {"injection_threshold": 1.5}},
        {"screen": {"injection_patterns": ["("]}},
        {"typo": 1},
        {"classifiers": {"typo": {"provider": "rules"}}},
    ],
)
def test_nonsense_is_refused(broken: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentSettings.model_validate({"models": MODELS} | broken)


def test_the_classifiers_are_sklearn_models_unless_configured() -> None:
    for settings in (shipped(), AgentSettings.model_validate({"models": MODELS})):
        for section in (settings.classifiers.injection, settings.classifiers.answerability):
            assert (section.provider, section.model) == ("sklearn", "")
