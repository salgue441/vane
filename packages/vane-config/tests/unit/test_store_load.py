import pytest
from pydantic import ValidationError

from vane_config.domain.errors import InvalidSettingsError
from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource


class ExampleSettings(Settings):
    interval_seconds: int = 60
    provider: str = "ollama"


def test_initial_load_exposes_validated_snapshot() -> None:
    store = SettingsStore(ExampleSettings, StubSource({"interval_seconds": 5}))

    assert store.current() == ExampleSettings(interval_seconds=5, provider="ollama")


def test_snapshot_is_immutable() -> None:
    store = SettingsStore(ExampleSettings, StubSource({}))

    with pytest.raises(ValidationError):
        store.current().interval_seconds = 1  # type: ignore[misc]


def test_initial_load_with_invalid_values_raises() -> None:
    with pytest.raises(InvalidSettingsError, match="interval_seconds"):
        SettingsStore(ExampleSettings, StubSource({"interval_seconds": "soon"}))


def test_initial_load_rejects_unknown_keys() -> None:
    with pytest.raises(InvalidSettingsError, match="typo"):
        SettingsStore(ExampleSettings, StubSource({"typo": 1}))


def test_initial_load_with_unreadable_source_raises() -> None:
    source = StubSource({})
    source.break_with("file missing")

    with pytest.raises(InvalidSettingsError, match="file missing"):
        SettingsStore(ExampleSettings, source)


@pytest.mark.parametrize("content", [None, [], "text", 3])
def test_initial_load_with_non_mapping_content_raises(content: object) -> None:
    with pytest.raises(InvalidSettingsError, match="mapping"):
        SettingsStore(ExampleSettings, StubSource(content))
