"""Maps provider names to factories, one table per port."""

from collections.abc import Callable, Mapping
from typing import Any, cast

from pydantic import create_model, model_validator

from vane_models.app.settings import ModelSection, ModelsSettings
from vane_models.ports.anomaly import AnomalyDetector
from vane_models.ports.chat import ChatModel
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder

type Environment = Mapping[str, str]
type ChatFactory = Callable[[ModelSection, Environment], ChatModel]
type EmbedderFactory = Callable[[ModelSection, Environment], Embedder]
type ClassifierFactory = Callable[[ModelSection, Environment, Embedder], TextClassifier]
type DetectorFactory = Callable[[ModelSection, Environment], AnomalyDetector]


class UnknownProviderError(ValueError):
    """A configuration names a provider that is not registered."""


class _Table[F]:
    """Named factories of one kind."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._factories: dict[str, F] = {}

    def register(self, name: str, factory: F) -> None:
        if name in self._factories:
            raise ValueError(f"{self.kind} provider {name!r} is already registered")
        self._factories[name] = factory

    def names(self) -> list[str]:
        return sorted(self._factories)

    def get(self, name: str) -> F:
        factory = self._factories.get(name)
        if factory is None:
            raise UnknownProviderError(
                f"unknown {self.kind} provider {name!r}; registered: {self.names()}"
            )
        return factory


class ProviderRegistry:
    """Provider name to factory, per port.

    Adding a provider is one adapter module and one ``register_*`` call; no
    caller changes. Factories receive the validated ``ModelSection`` and the
    environment (where secrets live).
    """

    def __init__(self) -> None:
        """Create an empty registry."""
        self._chat = _Table[ChatFactory]("chat")
        self._embedder = _Table[EmbedderFactory]("embedder")
        self._classifier = _Table[ClassifierFactory]("classifier")
        self._detector = _Table[DetectorFactory]("anomaly")

    def register_chat(self, name: str, factory: ChatFactory) -> None:
        """Register a chat provider; duplicate names are rejected."""
        self._chat.register(name, factory)

    def register_embedder(self, name: str, factory: EmbedderFactory) -> None:
        """Register an embedder provider; duplicate names are rejected."""
        self._embedder.register(name, factory)

    def register_classifier(self, name: str, factory: ClassifierFactory) -> None:
        """Register a classifier provider; duplicate names are rejected."""
        self._classifier.register(name, factory)

    def register_detector(self, name: str, factory: DetectorFactory) -> None:
        """Register an anomaly detector provider; duplicate names are rejected."""
        self._detector.register(name, factory)

    def chat_names(self) -> list[str]:
        """Return the registered chat providers, sorted."""
        return self._chat.names()

    def embedder_names(self) -> list[str]:
        """Return the registered embedder providers, sorted."""
        return self._embedder.names()

    def classifier_names(self) -> list[str]:
        """Return the registered classifier providers, sorted."""
        return self._classifier.names()

    def detector_names(self) -> list[str]:
        """Return the registered anomaly detector providers, sorted."""
        return self._detector.names()

    def create_chat(self, section: ModelSection, env: Environment) -> ChatModel:
        """Build the chat model selected by ``section``."""
        return self._chat.get(section.provider)(section, env)

    def create_embedder(self, section: ModelSection, env: Environment) -> Embedder:
        """Build the embedder selected by ``section``."""
        return self._embedder.get(section.provider)(section, env)

    def create_classifier(
        self, section: ModelSection, env: Environment, embedder: Embedder
    ) -> TextClassifier:
        """Build the classifier selected by ``section`` over ``embedder``."""
        return self._classifier.get(section.provider)(section, env, embedder)

    def create_detector(self, section: ModelSection, env: Environment) -> AnomalyDetector:
        """Build the anomaly detector selected by ``section``."""
        return self._detector.get(section.provider)(section, env)

    def check(self, settings: ModelsSettings) -> None:
        """Raise ``UnknownProviderError`` unless every named provider is registered."""
        self._chat.get(settings.chat.provider)
        self._embedder.get(settings.embedder.provider)
        if settings.classifier is not None:
            self._classifier.get(settings.classifier.provider)
        if settings.anomaly is not None:
            self._detector.get(settings.anomaly.provider)


def models_settings_for(registry: ProviderRegistry) -> type[ModelsSettings]:
    """Return a ``ModelsSettings`` subclass that rejects unregistered providers.

    Use it as the settings model (or as the type of a ``models`` field) so that
    an unknown provider name fails when the file is loaded, listing the names
    that are registered, instead of at first use.
    """

    def check(self: ModelsSettings) -> ModelsSettings:
        registry.check(self)
        return self

    validators: dict[str, Any] = {"providers_are_registered": model_validator(mode="after")(check)}
    return cast(
        "type[ModelsSettings]",
        create_model(
            "RegisteredModelsSettings", __base__=ModelsSettings, __validators__=validators
        ),
    )
