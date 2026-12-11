"""Wall-clock implementations of the time ports."""

import time


class SystemClock:
    """The operating system's monotonic clock."""

    def monotonic(self) -> float:
        """Return seconds from an arbitrary fixed origin."""
        return time.monotonic()


class SystemSleeper:
    """Blocks the calling thread."""

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds`` of wall-clock time."""
        time.sleep(seconds)
