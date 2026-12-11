"""Settings of the model layer, loaded through ``vane_config``."""

from decimal import Decimal
from typing import Annotated

from pydantic import Field, field_validator, model_validator

from vane_config.domain.settings import Settings
from vane_models.domain.urls import validate_http_url


class ModelSection(Settings):
    """Selects and configures one model.

    Attributes:
        provider: Registered provider name.
        model: Model id (chat, embedder), model file (sklearn classifier) or
            empty when the provider needs none. Always comes from configuration.
        base_url: http(s) endpoint for providers that talk HTTP.
        timeout_seconds: Per-request timeout.
        options: Provider-specific options, documented by each provider.

    """

    provider: Annotated[str, Field(min_length=1)]
    model: str = ""
    base_url: str | None = None
    timeout_seconds: Annotated[float, Field(gt=0)] = 60.0
    options: dict[str, object] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        return None if value is None else validate_http_url(value)


class RetrySettings(Settings):
    """Retry policy for chat and embedding calls."""

    max_attempts: Annotated[int, Field(ge=1)] = 3
    base_delay_seconds: Annotated[float, Field(ge=0)] = 0.5
    max_delay_seconds: Annotated[float, Field(ge=0)] = 30.0


class PriceSettings(Settings):
    """Price of a model in currency units per million tokens."""

    input_per_mtok: Annotated[Decimal, Field(ge=0)]
    output_per_mtok: Annotated[Decimal, Field(ge=0)]


class ModelsSettings(Settings):
    """The ``models`` section of a service's settings file.

    Chat and embedder settings are reloadable; ``classifier`` and ``anomaly``
    are optional because not every service uses them.

    Attributes:
        chat: The chat model.
        embedder: The embedder.
        classifier: Optional text classifier.
        anomaly: Optional anomaly detector.
        retry: Retry policy.
        prices: Price per ``provider/model``; models without an entry cost zero.

    """

    chat: ModelSection
    embedder: ModelSection
    classifier: ModelSection | None = None
    anomaly: ModelSection | None = None
    retry: RetrySettings = Field(default_factory=RetrySettings)
    prices: dict[str, PriceSettings] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _models_are_named(self) -> "ModelsSettings":
        for name, section in (("chat", self.chat), ("embedder", self.embedder)):
            if not section.model:
                raise ValueError(f"{name}.model must not be empty")
        return self

    @field_validator("prices")
    @classmethod
    def _price_keys(cls, prices: dict[str, PriceSettings]) -> dict[str, PriceSettings]:
        for key in prices:
            provider, _, model = key.partition("/")
            if not provider or not model:
                raise ValueError(f"price key {key!r} must look like provider/model")
        return prices
