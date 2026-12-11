"""The long-running loop: one cycle per interval until asked to stop."""

import logging
from collections.abc import Callable

from vane_runner.domain.cycle import CyclePorts, run_cycle
from vane_runner.domain.settings import RunnerSettings
from vane_runner.ports.shutdown import Shutdown
from vane_runner.ports.time import Clock

logger = logging.getLogger(__name__)


class RunLoop:
    """Runs cycles back to back, spaced by ``interval_seconds`` start to start."""

    def __init__(
        self,
        ports: CyclePorts,
        settings: Callable[[], RunnerSettings],
        clock: Clock,
        shutdown: Shutdown,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """Create the loop.

        Args:
            ports: The collaborators of each cycle.
            settings: Returns the current settings snapshot; called once per
                cycle, so a reload takes effect on the next cycle.
            clock: Measures how long a cycle took.
            shutdown: Tells the loop when to stop and doubles as its sleep.
            beat: Called before and after every cycle to signal liveness.

        """
        self._ports = ports
        self._settings = settings
        self._clock = clock
        self._shutdown = shutdown
        self._beat = beat

    def run(self) -> int:
        """Run cycles until a stop is requested.

        A stop request lets the current cycle finish. A cycle that takes
        longer than the interval is followed immediately by the next one;
        cycles never overlap.

        Returns:
            The number of cycles that were started.

        """
        cycles = 0
        while not self._shutdown.requested:
            settings = self._settings()
            started = self._clock.monotonic()
            self._beat()
            self._cycle(settings)
            self._beat()
            cycles += 1
            self._wait(settings.interval_seconds - (self._clock.monotonic() - started))
        return cycles

    def _cycle(self, settings: RunnerSettings) -> None:
        try:
            run_cycle(self._ports, settings.keep_snapshots, settings.anomaly)
        except Exception:
            logger.exception("cycle could not be recorded")

    def _wait(self, seconds: float) -> None:
        if seconds > 0 and not self._shutdown.requested:
            self._shutdown.wait(seconds)
