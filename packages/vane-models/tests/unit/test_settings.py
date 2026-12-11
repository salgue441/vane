from decimal import Decimal

import pytest
from pydantic import ValidationError

from vane_models.app.settings import ModelSection, ModelsSettings

VALID = {
    "chat": {"provider": "ollama", "model": "test-model"},
    "embedder": {"provider": "hashing", "model": "dim-64", "options": {"dimension": 64}},
}


def test_defaults() -> None:
    settings = ModelsSettings.model_validate(VALID)
    assert settings.chat.timeout_seconds == 60.0
    assert settings.chat.base_url is None
    assert settings.chat.options == {}
    assert settings.retry.max_attempts == 3
    assert settings.prices == {}
    assert settings.classifier is None
    assert settings.anomaly is None


def test_prices_are_decimals_keyed_by_provider_and_model() -> None:
    settings = ModelsSettings.model_validate(
        VALID | {"prices": {"hosted/test-model": {"input_per_mtok": 3, "output_per_mtok": "15.5"}}}
    )
    price = settings.prices["hosted/test-model"]
    assert (price.input_per_mtok, price.output_per_mtok) == (Decimal(3), Decimal("15.5"))


@pytest.mark.parametrize("key", ["nomodel", "/m", "p/"])
def test_price_keys_must_be_provider_slash_model(key: str) -> None:
    with pytest.raises(ValidationError, match="provider/model"):
        ModelsSettings.model_validate(
            VALID | {"prices": {key: {"input_per_mtok": 1, "output_per_mtok": 1}}}
        )


@pytest.mark.parametrize("url", ["ftp://x", "localhost:1", "file:///x"])
def test_base_url_must_be_http(url: str) -> None:
    with pytest.raises(ValidationError, match="http"):
        ModelSection.model_validate({"provider": "p", "model": "m", "base_url": url})


def test_base_url_trailing_slash_is_removed() -> None:
    section = ModelSection.model_validate(
        {"provider": "p", "model": "m", "base_url": "http://h/v1/"}
    )
    assert section.base_url == "http://h/v1"


@pytest.mark.parametrize(
    "patch",
    [
        {"chat": {"provider": "", "model": "m"}},
        {"chat": {"provider": "p", "model": ""}},
        {"embedder": {"provider": "p", "model": ""}},
        {"chat": {"provider": "p", "model": "m", "timeout_seconds": 0}},
        {"retry": {"max_attempts": 0}},
        {"retry": {"base_delay_seconds": -1}},
        {"unknown_key": 1},
    ],
)
def test_invalid_settings_are_rejected(patch: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ModelsSettings.model_validate(VALID | patch)


def test_negative_prices_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ModelsSettings.model_validate(
            VALID | {"prices": {"p/m": {"input_per_mtok": -1, "output_per_mtok": 1}}}
        )


def test_optional_sections_may_omit_the_model() -> None:
    settings = ModelsSettings.model_validate(
        VALID | {"classifier": {"provider": "rules"}, "anomaly": {"provider": "robust_zscore"}}
    )
    assert settings.classifier is not None
    assert settings.classifier.model == ""
