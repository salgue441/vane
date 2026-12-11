from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from vane_models.adapters.anthropic_chat import AnthropicChatModel
from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.adapters.ollama_chat import OllamaChatModel
from vane_models.adapters.ollama_embedder import OllamaEmbedder
from vane_models.adapters.openai_chat import OpenAICompatibleChatModel
from vane_models.adapters.openai_embedder import OpenAICompatibleEmbedder
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_models.adapters.rules_classifier import RulesClassifier
from vane_models.adapters.sklearn_classifier import SklearnTextClassifier
from vane_models.app.settings import ModelSection
from vane_models.providers import default_registry

if TYPE_CHECKING:
    from collections.abc import Callable


def _section(provider: str, model: str = "test-model", **kwargs: object) -> ModelSection:
    return ModelSection.model_validate({"provider": provider, "model": model, **kwargs})


def test_registers_every_documented_provider() -> None:
    registry = default_registry()
    assert registry.chat_names() == ["anthropic", "ollama", "openai_compatible"]
    assert registry.embedder_names() == ["hashing", "ollama", "openai_compatible"]
    assert registry.classifier_names() == ["rules", "sklearn"]
    assert registry.detector_names() == ["isolation_forest", "robust_zscore"]


def test_each_call_returns_an_independent_registry() -> None:
    first = default_registry()
    first.register_chat("extra", lambda _s, _e: None)  # type: ignore[arg-type,return-value]
    assert "extra" not in default_registry().chat_names()


def test_ollama_chat_defaults_to_the_local_daemon() -> None:
    model = default_registry().create_chat(_section("ollama"), {})
    assert isinstance(model, OllamaChatModel)


def test_ollama_rejects_a_bad_scheme_at_build_time_not_silently() -> None:
    with pytest.raises(ValueError, match="http"):
        _section("ollama", base_url="gopher://x")


def test_openai_compatible_chat_requires_a_base_url() -> None:
    registry = default_registry()
    with pytest.raises(ValueError, match="base_url"):
        registry.create_chat(_section("openai_compatible"), {})
    model = registry.create_chat(_section("openai_compatible", base_url="http://h/v1"), {})
    assert isinstance(model, OpenAICompatibleChatModel)


def test_openai_compatible_reads_the_api_key_from_the_named_variable() -> None:
    registry = default_registry()
    section = _section(
        "openai_compatible", base_url="http://h/v1", options={"api_key_env": "MY_KEY"}
    )
    model = registry.create_chat(section, {"MY_KEY": "secret"})
    assert "secret" not in repr(vars(model))
    assert isinstance(model, OpenAICompatibleChatModel)


def test_anthropic_needs_the_key_from_the_environment() -> None:
    registry = default_registry()
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        registry.create_chat(_section("anthropic"), {})
    model = registry.create_chat(_section("anthropic"), {"ANTHROPIC_API_KEY": "k"})
    assert isinstance(model, AnthropicChatModel)


def test_anthropic_options_set_the_default_token_cap() -> None:
    section = _section("anthropic", options={"default_max_tokens": 321})
    model = default_registry().create_chat(section, {"ANTHROPIC_API_KEY": "k"})
    assert model._default_max_tokens == 321  # type: ignore[attr-defined]


def test_option_types_are_checked() -> None:
    section = _section("anthropic", options={"default_max_tokens": "many"})
    with pytest.raises(ValueError, match="default_max_tokens"):
        default_registry().create_chat(section, {"ANTHROPIC_API_KEY": "k"})


def test_embedders() -> None:
    registry = default_registry()
    assert isinstance(registry.create_embedder(_section("ollama"), {}), OllamaEmbedder)
    section = _section("openai_compatible", base_url="http://h/v1", options={"dimension": 4})
    openai = registry.create_embedder(section, {})
    assert isinstance(openai, OpenAICompatibleEmbedder)
    assert openai.dimension == 4
    hashing = registry.create_embedder(_section("hashing", options={"dimension": 16}), {})
    assert isinstance(hashing, HashingEmbedder)
    assert hashing.dimension == 16


def test_rules_classifier_from_options() -> None:
    section = _section(
        "rules",
        model="",
        options={
            "default_label": "safe",
            "rules": [{"label": "bad", "keywords": ["drop table"]}],
        },
    )
    classifier = default_registry().create_classifier(section, {}, HashingEmbedder(4))
    assert isinstance(classifier, RulesClassifier)
    assert classifier.classify("please DROP TABLE x").label == "bad"


def test_rules_classifier_requires_a_default_label() -> None:
    with pytest.raises(ValueError, match="default_label"):
        default_registry().create_classifier(_section("rules", model=""), {}, HashingEmbedder(4))


def test_sklearn_classifier_loads_the_model_file(tmp_path: Path) -> None:
    embedder = HashingEmbedder(32)
    trained = SklearnTextClassifier(embedder)
    trained.fit(["alpha one", "alpha two", "beta one", "beta two"], ["a", "a", "b", "b"])
    path = tmp_path / "m.npz"
    trained.save(path)
    loaded = default_registry().create_classifier(
        _section("sklearn", model=str(path)), {}, embedder
    )
    assert isinstance(loaded, SklearnTextClassifier)
    assert loaded.labels == ("a", "b")


def test_detectors() -> None:
    registry = default_registry()
    zscore = registry.create_detector(
        _section("robust_zscore", model="", options={"threshold": 5}), {}
    )
    assert isinstance(zscore, RobustZScoreDetector)
    forest = registry.create_detector(
        _section("isolation_forest", model="", options={"random_state": 3}), {}
    )
    assert isinstance(forest, IsolationForestDetector)


@pytest.mark.parametrize(
    ("kind", "section", "message"),
    [
        (
            "chat",
            _section("openai_compatible", base_url="http://h", options={"strict_schema": "yes"}),
            "strict_schema",
        ),
        (
            "chat",
            _section("openai_compatible", base_url="http://h", options={"max_tokens_field": 3}),
            "max_tokens_field",
        ),
        ("embedder", _section("hashing", options={"dimension": True}), "dimension"),
        (
            "detector",
            _section("robust_zscore", model="", options={"threshold": "high"}),
            "threshold",
        ),
        (
            "detector",
            _section("isolation_forest", model="", options={"contamination": [1]}),
            "contamination",
        ),
        (
            "classifier",
            _section("rules", model="", options={"default_label": "d", "rules": "x"}),
            "rules",
        ),
        (
            "classifier",
            _section(
                "rules", model="", options={"default_label": "d", "rules": [{"keywords": ["a"]}]}
            ),
            "label",
        ),
    ],
)
def test_invalid_options_are_rejected_with_the_option_name(
    kind: str, section: ModelSection, message: str
) -> None:
    registry = default_registry()
    creators: dict[str, Callable[[], object]] = {
        "chat": lambda: registry.create_chat(section, {}),
        "embedder": lambda: registry.create_embedder(section, {}),
        "detector": lambda: registry.create_detector(section, {}),
        "classifier": lambda: registry.create_classifier(section, {}, HashingEmbedder(4)),
    }
    with pytest.raises(ValueError, match=message):
        creators[kind]()
