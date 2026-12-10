"""Reload trigger driven by SIGHUP."""

import signal
import threading
from collections.abc import Callable
from types import FrameType

from vane_config.ports.reloadable import Reloadable


def install_sighup(target: Reloadable) -> Callable[[], None]:
    """Reload ``target`` whenever the process receives SIGHUP.

    The reload runs on a short-lived thread, never inside the signal handler,
    so it cannot deadlock with a reload already in progress on the main
    thread. Must be called from the main thread. Returns a function that
    restores the previous handler.
    """

    def handle(_signum: int, _frame: FrameType | None) -> None:
        threading.Thread(target=target.reload, name="settings-sighup", daemon=True).start()

    previous = signal.signal(signal.SIGHUP, handle)

    def restore() -> None:
        signal.signal(signal.SIGHUP, previous)

    return restore
