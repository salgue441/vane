"""Composition root: registers every provider the package ships.

Adapters that pull in heavy libraries (``anthropic``, ``scikit-learn``) are
imported inside their factories, so building the registry stays cheap.
"""

from collections.abc import Mapping
from pathlib import Path

from vane_models.adapters.hashing_embedder import DEFAULT_DIMENSION, HashingEmbedder
from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_chat import OllamaChatModel
from vane_models.adapters.ollama_embedder import OllamaEmbedder
from vane_models.adapters.openai_chat import OpenAICompatibleChatModel
from vane_models.adapters.openai_embedder import OpenAICompatibleEmbedder
from vane_models.adapters.robust_zscore import (
    DEFAULT_MIN_POINTS,
    DEFAULT_THRESHOLD,
    RobustZScoreDetector,
)
from vane_models.adapters.rules_classifier import RulesClassifier
from vane_models.app.registry import Environment, ProviderRegistry
from vane_models.app.settings import ModelSection
from vane_models.domain.rules import Rule
from vane_models.ports.anomaly import AnomalyDetector
from vane_models.ports.chat import ChatModel
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OPENAI_KEY_ENV = "OPENAI_API_KEY"


def default_registry() -> ProviderRegistry:
    """Return a new registry holding every shipped provider.

    Chat: ``ollama``, ``openai_compatible``, ``anthropic``. Embedders:
    ``ollama``, ``openai_compatible``, ``hashing``. Classifiers: ``rules``,
    ``sklearn``. Detectors: ``robust_zscore``, ``isolation_forest``.
    """
    registry = ProviderRegistry()
    registry.register_chat("ollama", _ollama_chat)
    registry.register_chat("openai_compatible", _openai_chat)
    registry.register_chat("anthropic", _anthropic_chat)
    registry.register_embedder("ollama", _ollama_embedder)
    registry.register_embedder("openai_compatible", _openai_embedder)
    registry.register_embedder("hashing", _hashing_embedder)
    registry.register_classifier("rules", _rules_classifier)
    registry.register_classifier("sklearn", _sklearn_classifier)
    registry.register_detector("robust_zscore", _robust_zscore)
    registry.register_detector("isolation_forest", _isolation_forest)
    return registry


def _int(options: Mapping[str, object], key: str, default: int) -> int:
    value = options.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"option {key!r} must be an integer")
    return value


def _float(options: Mapping[str, object], key: str, default: float) -> float:
    value = options.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"option {key!r} must be a number")
    return float(value)


def _text(options: Mapping[str, object], key: str, default: str) -> str:
    value = options.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"option {key!r} must be a string")
    return value


def _flag(options: Mapping[str, object], key: str, default: bool) -> bool:
    value = options.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"option {key!r} must be true or false")
    return value


def _http(section: ModelSection, headers: Mapping[str, str], default_url: str | None) -> JsonHttp:
    url = section.base_url or default_url
    if url is None:
        raise ValueError(f"provider {section.provider!r} requires base_url")
    return JsonHttp(url, timeout_seconds=section.timeout_seconds, headers=headers)


def _bearer(section: ModelSection, env: Environment) -> dict[str, str]:
    key_env = _text(section.options, "api_key_env", DEFAULT_OPENAI_KEY_ENV)
    api_key = env.get(key_env)
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def _ollama_chat(section: ModelSection, env: Environment) -> ChatModel:  # noqa: ARG001
    return OllamaChatModel(
        section.model, http=_http(section, {}, OLLAMA_URL), options=section.options
    )


def _openai_chat(section: ModelSection, env: Environment) -> ChatModel:
    return OpenAICompatibleChatModel(
        section.model,
        http=_http(section, _bearer(section, env), None),
        max_tokens_field=_text(section.options, "max_tokens_field", "max_tokens"),
        strict_schema=_flag(section.options, "strict_schema", True),
    )


def _anthropic_chat(section: ModelSection, env: Environment) -> ChatModel:
    from vane_models.adapters.anthropic_chat import (  # noqa: PLC0415 - defer the heavy SDK import
        DEFAULT_MAX_TOKENS,
        AnthropicChatModel,
        create_client,
    )

    client = create_client(env, timeout_seconds=section.timeout_seconds, base_url=section.base_url)
    return AnthropicChatModel(
        section.model,
        client=client,
        default_max_tokens=_int(section.options, "default_max_tokens", DEFAULT_MAX_TOKENS),
    )


def _optional_dimension(section: ModelSection) -> int | None:
    return _int(section.options, "dimension", 0) or None


def _ollama_embedder(section: ModelSection, env: Environment) -> Embedder:  # noqa: ARG001
    return OllamaEmbedder(
        section.model, http=_http(section, {}, OLLAMA_URL), dimension=_optional_dimension(section)
    )


def _openai_embedder(section: ModelSection, env: Environment) -> Embedder:
    return OpenAICompatibleEmbedder(
        section.model,
        http=_http(section, _bearer(section, env), None),
        dimension=_optional_dimension(section),
    )


def _hashing_embedder(section: ModelSection, env: Environment) -> Embedder:  # noqa: ARG001
    return HashingEmbedder(_int(section.options, "dimension", DEFAULT_DIMENSION))


def _rules_classifier(
    section: ModelSection,
    env: Environment,  # noqa: ARG001
    embedder: Embedder,  # noqa: ARG001
) -> TextClassifier:
    raw_rules = section.options.get("rules", [])
    if not isinstance(raw_rules, list):
        raise ValueError("option 'rules' must be a list")
    default_label = _text(section.options, "default_label", "")
    if not default_label:
        raise ValueError("option 'default_label' is required for the rules classifier")
    return RulesClassifier([_rule(entry) for entry in raw_rules], default_label=default_label)


def _rule(entry: object) -> Rule:
    if not isinstance(entry, dict) or not isinstance(entry.get("label"), str):
        raise ValueError("each rule needs a string 'label'")
    return Rule(
        entry["label"],
        keywords=tuple(str(k) for k in entry.get("keywords", [])),
        patterns=tuple(str(p) for p in entry.get("patterns", [])),
    )


def _sklearn_classifier(
    section: ModelSection,
    env: Environment,  # noqa: ARG001
    embedder: Embedder,
) -> TextClassifier:
    from vane_models.adapters.sklearn_classifier import (  # noqa: PLC0415 - defer scikit-learn
        SklearnTextClassifier,
    )

    return SklearnTextClassifier.load(Path(section.model), embedder)


def _robust_zscore(section: ModelSection, env: Environment) -> AnomalyDetector:  # noqa: ARG001
    return RobustZScoreDetector(
        threshold=_float(section.options, "threshold", DEFAULT_THRESHOLD),
        min_points=_int(section.options, "min_points", DEFAULT_MIN_POINTS),
    )


def _isolation_forest(section: ModelSection, env: Environment) -> AnomalyDetector:  # noqa: ARG001
    from vane_models.adapters.isolation_forest import (  # noqa: PLC0415 - defer scikit-learn
        IsolationForestDetector,
    )

    contamination = section.options.get("contamination", "auto")
    if not isinstance(contamination, str | float | int) or isinstance(contamination, bool):
        raise ValueError("option 'contamination' must be 'auto' or a number")
    return IsolationForestDetector(
        random_state=_int(section.options, "random_state", 0),
        n_estimators=_int(section.options, "n_estimators", 100),
        contamination=contamination if isinstance(contamination, str) else float(contamination),
    )
