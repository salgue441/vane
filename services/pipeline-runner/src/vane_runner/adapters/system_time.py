"""Wall-clock implementations of the time ports."""

import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from vane_runner.domain.run_id import format_run_id
from vane_runner.ports.time import Clock


class SystemClock:
    """The operating system's clocks."""

    def now(self) -> datetime:
        """Return the current UTC time."""
        return datetime.now(UTC)

    def monotonic(self) -> float:
        """Return seconds from an arbitrary fixed origin that never goes back."""
        return time.monotonic()


def _random_token() -> str:
    return secrets.token_hex(3)


class TimestampRunIds:
    """Run ids from the clock's time, strictly increasing even within one second."""

    def __init__(self, clock: Clock, token: Callable[[], str] = _random_token) -> None:
        """Take times from ``clock`` and tokens from ``token``."""
        self._clock = clock
        self._token = token
        self._last: datetime | None = None

    def next_id(self) -> str:
        """Return a new id, later than every id returned before."""
        moment = self._clock.now().replace(microsecond=0)
        if self._last is not None and moment <= self._last:
            moment = self._last + timedelta(seconds=1)
        self._last = moment
        return format_run_id(moment, self._token())
