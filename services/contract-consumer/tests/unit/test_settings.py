from pathlib import Path

import pytest
from pydantic import ValidationError

from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.store import SettingsStore
from vane_consumer.domain.settings import ConsumerSettings

CONFIG = Path(__file__).resolve().parents[4] / "config" / "contract-consumer.yaml"


def test_defaults_match_the_plan() -> None:
    settings = ConsumerSettings()
    assert settings.max_rows == 5000
    assert settings.max_seconds == 2.0
    assert settings.topic_prefix == "vane.f1."
    assert settings.telemetry_topic_prefix == "vane.telemetry."
    assert settings.dlq_topic == "vane.dlq"


@pytest.mark.parametrize(
    "field",
    ["max_rows", "max_seconds", "poll_timeout_seconds", "max_flush_failures", "poll_max_messages"],
)
def test_thresholds_must_be_positive(field: str) -> None:
    with pytest.raises(ValidationError):
        ConsumerSettings(**{field: 0})


def test_flush_backoff_may_be_zero_but_not_negative() -> None:
    assert ConsumerSettings(flush_retry_backoff_seconds=0).flush_retry_backoff_seconds == 0
    with pytest.raises(ValidationError):
        ConsumerSettings(flush_retry_backoff_seconds=-1)


def test_unknown_keys_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ConsumerSettings(max_row=5)  # type: ignore[call-arg]  # deliberate typo


def test_the_shipped_config_file_loads_through_the_store() -> None:
    store = SettingsStore(ConsumerSettings, YamlFileSource(CONFIG))
    assert store.current().max_rows == 5000
