"""Cooperative shutdown backed by a ``threading.Event`` and stop signals."""

import signal
import threading
from collections.abc import Callable
from types import FrameType

_STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)


class EventShutdown:
    """A stop request that can be waited on."""

    def __init__(self) -> None:
        """Create a shutdown that has not been requested."""
        self._event = threading.Event()

    @property
    def requested(self) -> bool:
        """Whether a stop has been requested."""
        return self._event.is_set()

    def request(self) -> None:
        """Ask the loop to stop after its current cycle."""
        self._event.set()

    def wait(self, timeout: float) -> bool:
        """Block for up to ``timeout`` seconds; return whether a stop was requested."""
        return self._event.wait(timeout)


def install_stop_signals(shutdown: EventShutdown) -> Callable[[], None]:
    """Request ``shutdown`` when the process gets SIGTERM or SIGINT.

    Must be called from the main thread.

    Returns:
        A function that restores the previous handlers.

    """

    def handle(_signum: int, _frame: FrameType | None) -> None:
        shutdown.request()

    previous = {signum: signal.signal(signum, handle) for signum in _STOP_SIGNALS}

    def restore() -> None:
        for signum, handler in previous.items():
            signal.signal(signum, handler)

    return restore
