"""Reload trigger that follows changes to a settings file."""

import threading
from pathlib import Path

from watchfiles import Change, watch

from vane_config.ports.reloadable import Reloadable


class FileWatcher:
    """A background thread that reloads a store when its file changes.

    The parent directory is watched rather than the file, so editors and
    deploy tools that save by writing a temporary file and renaming it over
    the original are seen as well.
    """

    def __init__(self, target: Reloadable, path: Path, *, poll: bool = False) -> None:
        """Prepare the watcher; call ``start`` to begin.

        ``poll`` forces polling, for filesystems without change notifications
        such as some container bind mounts.
        """
        self._target = target
        self._path = path.resolve()
        self._poll = poll
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="settings-watcher", daemon=True)

    def start(self) -> None:
        """Start watching and return once the watch is established."""
        self._thread.start()
        self._ready.wait()

    def stop(self) -> None:
        """Stop watching and wait for the thread to finish."""
        self._stop.set()
        self._thread.join()

    def is_alive(self) -> bool:
        """Report whether the watcher thread is still running."""
        return self._thread.is_alive()

    def _is_settings_file(self, _change: Change, changed: str) -> bool:
        return Path(changed) == self._path

    def _run(self) -> None:
        changes = watch(
            self._path.parent,
            watch_filter=self._is_settings_file,
            stop_event=self._stop,
            force_polling=self._poll,
            yield_on_timeout=True,
            rust_timeout=100,
            debounce=50,
        )
        for batch in changes:
            self._ready.set()
            if batch:
                self._target.reload()
        self._ready.set()


def start_watching(target: Reloadable, path: Path, *, poll: bool = False) -> FileWatcher:
    """Create and start a watcher for ``path``."""
    watcher = FileWatcher(target, path, poll=poll)
    watcher.start()
    return watcher
