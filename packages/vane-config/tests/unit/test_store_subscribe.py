import pytest

from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource


class ExampleSettings(Settings):
    interval_seconds: int = 60


type Change = tuple[ExampleSettings, ExampleSettings]


def changed_store() -> tuple[SettingsStore[ExampleSettings], StubSource]:
    source = StubSource({"interval_seconds": 60})
    store = SettingsStore(ExampleSettings, source)
    source.replace({"interval_seconds": 5})
    return store, source


def test_subscriber_receives_previous_and_current_snapshot() -> None:
    store, _ = changed_store()
    seen: list[Change] = []
    store.subscribe(lambda old, new: seen.append((old, new)))

    store.reload()

    assert seen == [(ExampleSettings(interval_seconds=60), ExampleSettings(interval_seconds=5))]


def test_subscriber_is_not_called_when_nothing_changed() -> None:
    store = SettingsStore(ExampleSettings, StubSource({}))
    seen: list[Change] = []
    store.subscribe(lambda old, new: seen.append((old, new)))

    store.reload()

    assert seen == []


def test_subscriber_is_not_called_on_rejection() -> None:
    store, source = changed_store()
    source.break_with("gone")
    seen: list[Change] = []
    store.subscribe(lambda old, new: seen.append((old, new)))

    store.reload()

    assert seen == []


def test_failing_subscriber_does_not_block_others_or_the_swap(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store, _ = changed_store()
    seen: list[Change] = []

    def explode(_old: ExampleSettings, _new: ExampleSettings) -> None:
        raise RuntimeError("subscriber bug")

    store.subscribe(explode)
    store.subscribe(lambda old, new: seen.append((old, new)))

    store.reload()

    assert len(seen) == 1
    assert store.current().interval_seconds == 5
    assert "subscriber bug" in caplog.text


def test_unsubscribe_stops_notifications() -> None:
    store, _ = changed_store()
    seen: list[Change] = []
    unsubscribe = store.subscribe(lambda old, new: seen.append((old, new)))

    unsubscribe()
    store.reload()

    assert seen == []


def test_subscriber_sees_the_new_snapshot_as_current() -> None:
    store, _ = changed_store()
    seen: list[int] = []
    store.subscribe(lambda _old, _new: seen.append(store.current().interval_seconds))

    store.reload()

    assert seen == [5]
