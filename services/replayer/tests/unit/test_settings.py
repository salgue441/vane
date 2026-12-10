from pathlib import Path

import pytest
from pydantic import ValidationError

from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.store import SettingsStore
from vane_replayer.domain.settings import ReplayerSettings

CONFIG = Path(__file__).parents[4] / "config" / "replayer.yaml"


def test_defaults_match_the_plan() -> None:
    settings = ReplayerSettings()

    assert (settings.live_season, settings.speed) == (2024, 600.0)
    assert (settings.max_idle_seconds, settings.batch_size) == (5.0, 1000)


def test_committed_config_loads_through_the_settings_store() -> None:
    store = SettingsStore(ReplayerSettings, YamlFileSource(CONFIG))

    assert store.current() == ReplayerSettings()


@pytest.mark.parametrize(
    "values",
    [{"speed": 0}, {"speed": -1}, {"max_idle_seconds": -0.1}, {"batch_size": 0}, {"unknown": 1}],
)
def test_invalid_values_are_rejected(values: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        ReplayerSettings.model_validate(values)
