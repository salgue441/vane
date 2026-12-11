"""Translates termination signals into a stop request."""

import signal
import threading
from collections.abc import Callable
from types import FrameType

_STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


def install_stop_handlers(stop: threading.Event) -> Callable[[], None]:
    """Set ``stop`` when the process receives SIGTERM or SIGINT.

    Must be called from the main thread. Returns a function that restores
    the previous handlers.
    """

    def handle(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    previous = {sig: signal.signal(sig, handle) for sig in _STOP_SIGNALS}

    def restore() -> None:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

    return restore
