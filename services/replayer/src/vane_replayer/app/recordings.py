"""Downloaded sessions, ready to be replayed."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass

from vane_replayer.domain.openf1 import LapTimes, Record, lap_times
from vane_replayer.domain.recording import RecordingMeta, chunk_name
from vane_replayer.ports.recordings import RecordingCache

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Recording:
    """One downloaded session. Telemetry is read a window at a time."""

    meta: RecordingMeta
    times: LapTimes
    cache: RecordingCache

    def records(self, name: str) -> list[Record]:
        """Return one of the session's record sets."""
        return self.cache.read(self.meta.session_key, name)

    def windows(self) -> Iterator[tuple[list[Record], list[Record]]]:
        """Yield the car and position records of each time window, in order."""
        for index in range(self.meta.chunks):
            car = self.records(chunk_name("car_data", index))
            yield car, self.records(chunk_name("location", index))


def load_recordings(cache: RecordingCache) -> dict[str, Recording]:
    """Return the finished recordings by the source reference of our session."""
    recordings = {}
    for meta in cache.finished():
        times = lap_times(cache.read(meta.session_key, "laps"))
        if times is None:
            logger.warning("recording %s has no lap times; ignoring it", meta.session_key)
            continue
        recordings[meta.session_ref] = Recording(meta, times, cache)
    return recordings
