"""Wall clock implementation of the clock port."""

import time
from datetime import UTC, datetime


class SystemClock:
    """Reads and waits on real time."""

    def now(self) -> datetime:
        """Return the current time in UTC."""
        return datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds``."""
        time.sleep(seconds)
