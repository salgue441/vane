from pathlib import Path

import pytest
from pydantic import ValidationError

from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.store import SettingsStore
from vane_runner.domain.settings import RunnerSettings

CONFIG = Path(__file__).parents[4] / "config" / "pipeline-runner.yaml"


def test_defaults_match_the_plan() -> None:
    settings = RunnerSettings()

    assert (settings.interval_seconds, settings.keep_snapshots) == (60, 5)
    assert settings.gold_schema == "gold"
    assert settings.dbt_vars == {}


def test_committed_config_loads_through_the_settings_store() -> None:
    store = SettingsStore(RunnerSettings, YamlFileSource(CONFIG))

    assert store.current() == RunnerSettings()


def test_dbt_vars_are_accepted() -> None:
    settings = RunnerSettings.model_validate({"dbt_vars": {"bronze_root": "/b", "limit": 3}})

    assert settings.dbt_vars == {"bronze_root": "/b", "limit": 3}


@pytest.mark.parametrize(
    "values",
    [
        {"interval_seconds": 0},
        {"keep_snapshots": 0},
        {"gold_schema": ""},
        {"gold_schema": "gold; drop"},
        {"unknown": 1},
    ],
)
def test_invalid_values_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RunnerSettings.model_validate(values)


def test_the_default_detectors_are_the_robust_zscore_and_the_isolation_forest() -> None:
    detectors = RunnerSettings().detectors

    assert (detectors.dlq_rate.provider, detectors.dlq_rate.options) == ("robust_zscore", {})
    assert detectors.laps.provider == "isolation_forest"
    assert detectors.laps.options == {"random_state": 0}


@pytest.mark.parametrize(
    "detectors",
    [{"laps": {"provider": ""}}, {"laps": {}}, {"typo": {"provider": "robust_zscore"}}],
)
def test_a_detector_needs_a_provider_and_a_known_use(detectors: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RunnerSettings.model_validate({"detectors": detectors})
