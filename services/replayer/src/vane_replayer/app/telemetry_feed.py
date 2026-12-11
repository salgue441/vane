"""Publishes one session's telemetry as the replay's clock reaches it."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from vane_replayer.app.recordings import Recording
from vane_replayer.domain.telemetry import Sample, TelemetryContext, samples
from vane_replayer.ports.telemetry import TelemetryPublisher

_BEAT_EVERY = 10_000


@dataclass(frozen=True, slots=True)
class SessionTelemetry:
    """A session's recording and what turns it into messages."""

    recording: Recording
    context: TelemetryContext

    def samples(self) -> Iterator[Sample]:
        """Yield every message of the session, in time order."""
        for car, position in self.recording.windows():
            yield from samples(car, position, self.context)


class TelemetryFeed:
    """A cursor over a session's messages."""

    def __init__(
        self,
        telemetry: SessionTelemetry,
        publisher: TelemetryPublisher,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """Publish ``telemetry`` through ``publisher``."""
        self._samples = telemetry.samples()
        self._publisher = publisher
        self._beat = beat
        self._next = next(self._samples, None)
        self.published = 0

    def skip_until(self, at_ms: int) -> None:
        """Pass over the messages up to ``at_ms``, published by an earlier run."""
        while self._next is not None and self._next.at_ms <= at_ms:
            self._next = next(self._samples, None)

    def publish_until(self, at_ms: int | None) -> None:
        """Publish the messages up to ``at_ms``, or all that are left, and flush."""
        while self._next is not None and (at_ms is None or self._next.at_ms <= at_ms):
            self._publisher.publish(self._next)
            self.published += 1
            if self.published % _BEAT_EVERY == 0:
                self._beat()
            self._next = next(self._samples, None)
        self._publisher.flush()
