from vane_config.domain.outcome import Applied, Rejected, Unchanged
from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource


class ExampleSettings(Settings):
    interval_seconds: int = 60


def make_store(source: StubSource) -> SettingsStore[ExampleSettings]:
    return SettingsStore(ExampleSettings, source)


def test_reload_applies_changed_content() -> None:
    source = StubSource({"interval_seconds": 60})
    store = make_store(source)
    source.replace({"interval_seconds": 5})

    outcome = store.reload()

    assert outcome == Applied(
        previous=ExampleSettings(interval_seconds=60),
        current=ExampleSettings(interval_seconds=5),
    )
    assert store.current().interval_seconds == 5


def test_reload_with_identical_content_is_unchanged() -> None:
    store = make_store(StubSource({"interval_seconds": 60}))

    assert store.reload() == Unchanged()


def test_invalid_reload_is_rejected_and_keeps_previous_snapshot() -> None:
    source = StubSource({"interval_seconds": 60})
    store = make_store(source)
    source.replace({"interval_seconds": "soon"})

    outcome = store.reload()

    assert isinstance(outcome, Rejected)
    assert "interval_seconds" in outcome.reason
    assert store.current().interval_seconds == 60


def test_unreadable_source_is_rejected_and_keeps_previous_snapshot() -> None:
    source = StubSource({"interval_seconds": 60})
    store = make_store(source)
    source.break_with("file deleted")

    assert store.reload() == Rejected(reason="file deleted")
    assert store.current().interval_seconds == 60


def test_non_mapping_content_is_rejected() -> None:
    source = StubSource({})
    store = make_store(source)
    source.replace(["not", "a", "mapping"])

    outcome = store.reload()

    assert isinstance(outcome, Rejected)
    assert "mapping" in outcome.reason


def test_rejections_are_counted() -> None:
    source = StubSource({})
    store = make_store(source)
    source.break_with("gone")

    store.reload()
    store.reload()

    assert store.rejections == 2


def test_store_recovers_after_a_rejection() -> None:
    source = StubSource({"interval_seconds": 60})
    store = make_store(source)
    source.break_with("gone")
    store.reload()
    source.replace({"interval_seconds": 7})

    assert isinstance(store.reload(), Applied)
    assert store.current().interval_seconds == 7


def test_rejection_reason_does_not_echo_the_offending_value() -> None:
    source = StubSource({"interval_seconds": 60})
    store = make_store(source)
    source.replace({"interval_seconds": "s3cr3t-pasted-by-mistake"})

    outcome = store.reload()

    assert isinstance(outcome, Rejected)
    assert "interval_seconds" in outcome.reason
    assert "s3cr3t" not in outcome.reason
