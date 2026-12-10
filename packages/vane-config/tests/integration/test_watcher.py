import os
import signal
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore

pytestmark = pytest.mark.integration

DEADLINE_SECONDS = 5.0


class ExampleSettings(Settings):
    interval_seconds: int = 60


def wait_until(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + DEADLINE_SECONDS
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


@pytest.fixture
def settings_file(tmp_path: Path) -> Path:
    file = tmp_path / "settings.yaml"
    file.write_text("interval_seconds: 60\n")
    return file


@pytest.fixture
def store(settings_file: Path) -> SettingsStore[ExampleSettings]:
    return SettingsStore(ExampleSettings, YamlFileSource(settings_file))


@pytest.fixture
def watching(store: SettingsStore[ExampleSettings], settings_file: Path) -> Iterator[None]:
    watcher = start_watching(store, settings_file)
    try:
        yield
    finally:
        watcher.stop()


@pytest.mark.usefixtures("watching")
def test_edit_is_applied_to_a_running_store(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    settings_file.write_text("interval_seconds: 5\n")

    assert wait_until(lambda: store.current().interval_seconds == 5)


@pytest.mark.usefixtures("watching")
def test_save_by_atomic_rename_is_applied(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    temporary = settings_file.with_suffix(".tmp")
    temporary.write_text("interval_seconds: 9\n")
    temporary.replace(settings_file)

    assert wait_until(lambda: store.current().interval_seconds == 9)


@pytest.mark.usefixtures("watching")
def test_invalid_edit_keeps_running_snapshot_then_recovers(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    settings_file.write_text("interval_seconds: soon\n")
    assert wait_until(lambda: store.rejections >= 1)
    assert store.current().interval_seconds == 60

    settings_file.write_text("interval_seconds: 7\n")

    assert wait_until(lambda: store.current().interval_seconds == 7)


@pytest.mark.usefixtures("watching")
def test_deleting_the_file_keeps_running_snapshot(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    settings_file.unlink()

    assert wait_until(lambda: store.rejections >= 1)
    assert store.current().interval_seconds == 60


@pytest.mark.usefixtures("watching")
def test_unrelated_files_in_the_directory_do_not_trigger_reloads(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    reloads: list[int] = []
    store.subscribe(lambda _old, new: reloads.append(new.interval_seconds))

    (settings_file.parent / "other.yaml").write_text("interval_seconds: 1\n")
    settings_file.write_text("interval_seconds: 3\n")

    assert wait_until(lambda: reloads == [3])


def test_stop_ends_the_watcher_thread(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    watcher = start_watching(store, settings_file)

    watcher.stop()

    assert not watcher.is_alive()


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="SIGHUP is POSIX only")
def test_sighup_triggers_a_reload(
    store: SettingsStore[ExampleSettings], settings_file: Path
) -> None:
    assert threading.current_thread() is threading.main_thread()
    restore = install_sighup(store)
    try:
        settings_file.write_text("interval_seconds: 11\n")
        os.kill(os.getpid(), signal.SIGHUP)

        assert wait_until(lambda: store.current().interval_seconds == 11)
    finally:
        restore()
