"""Waits between events so a replay follows the simulated clock."""

from vane_replayer.domain.pacing import wait_seconds
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.ports.time import Sleeper


class Pacer:
    """Sleeps for the capped, scaled gap between consecutive event times."""

    def __init__(self, sleeper: Sleeper) -> None:
        """Start with no previous event, so the first event is not delayed."""
        self._sleeper = sleeper
        self._previous_ms: int | None = None

    def wait_until(self, at_ms: int, settings: ReplayerSettings) -> None:
        """Wait before the event at ``at_ms``, using the given settings snapshot.

        The snapshot is passed in, not read, so the caller decides when a
        settings reload takes effect.
        """
        if self._previous_ms is not None:
            seconds = wait_seconds(
                at_ms - self._previous_ms,
                speed=settings.speed,
                max_idle_seconds=settings.max_idle_seconds,
            )
            if seconds > 0:
                self._sleeper.sleep(seconds)
        self._previous_ms = at_ms
