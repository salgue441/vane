"""Builds ports from settings, with cross-cutting decorators applied."""

from decimal import Decimal

from vane_models.app.metered import MeteredChatModel
from vane_models.app.registry import Environment, ProviderRegistry
from vane_models.app.retry import (
    RetryingChatModel,
    RetryingEmbedder,
    RetryPolicy,
    RetryRuntime,
)
from vane_models.app.settings import ModelsSettings, RetrySettings
from vane_models.app.usage import CostingRecorder
from vane_models.domain.pricing import Price, PriceTable
from vane_models.ports.anomaly import AnomalyDetector
from vane_models.ports.chat import ChatModel
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder
from vane_models.ports.usage import UsageRecorder


def build_chat_model(
    settings: ModelsSettings,
    registry: ProviderRegistry,
    env: Environment,
    *,
    recorder: UsageRecorder | None = None,
    runtime: RetryRuntime = RetryRuntime(),  # noqa: B008 - frozen, shared default
) -> ChatModel:
    """Build the configured chat model wrapped in metering (optional) and retries.

    Each attempt is metered; costs come from ``settings.prices``.

    Args:
        settings: The ``models`` settings snapshot.
        registry: Where providers are looked up.
        env: Environment variables, the home of secrets.
        recorder: Receives one event per attempt when given.
        runtime: Sleep and jitter functions, injectable for tests.

    Raises:
        UnknownProviderError: The provider is not registered.

    """
    model: ChatModel = registry.create_chat(settings.chat, env)
    if recorder is not None:
        costing = CostingRecorder(recorder, price_table(settings))
        model = MeteredChatModel(
            model, costing, model=settings.chat.model, provider=settings.chat.provider
        )
    return RetryingChatModel(model, _policy(settings.retry), sleep=runtime.sleep, rng=runtime.rng)


def build_embedder(
    settings: ModelsSettings,
    registry: ProviderRegistry,
    env: Environment,
    *,
    runtime: RetryRuntime = RetryRuntime(),  # noqa: B008 - frozen, shared default
) -> Embedder:
    """Build the configured embedder wrapped in retries."""
    embedder = registry.create_embedder(settings.embedder, env)
    return RetryingEmbedder(embedder, _policy(settings.retry), sleep=runtime.sleep, rng=runtime.rng)


def build_classifier(
    settings: ModelsSettings,
    registry: ProviderRegistry,
    env: Environment,
    embedder: Embedder,
) -> TextClassifier:
    """Build the configured classifier over ``embedder``.

    Raises:
        ValueError: The settings have no ``classifier`` section.

    """
    if settings.classifier is None:
        raise ValueError("settings have no classifier section")
    return registry.create_classifier(settings.classifier, env, embedder)


def build_detector(
    settings: ModelsSettings, registry: ProviderRegistry, env: Environment
) -> AnomalyDetector:
    """Build the configured anomaly detector.

    Raises:
        ValueError: The settings have no ``anomaly`` section.

    """
    if settings.anomaly is None:
        raise ValueError("settings have no anomaly section")
    return registry.create_detector(settings.anomaly, env)


def _policy(retry: RetrySettings) -> RetryPolicy:
    return RetryPolicy(retry.max_attempts, retry.base_delay_seconds, retry.max_delay_seconds)


def price_table(settings: ModelsSettings) -> PriceTable:
    """Return the prices of ``settings`` as a lookup table."""
    return PriceTable(
        {
            key: Price(Decimal(p.input_per_mtok), Decimal(p.output_per_mtok))
            for key, p in settings.prices.items()
        }
    )
