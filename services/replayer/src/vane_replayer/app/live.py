"""Live replay: apply a season's sessions as events on a simulated clock."""

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from operator import attrgetter

from vane_config.domain.store import SettingsStore
from vane_replayer.app.backfill import BulkWriter, load_reference
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.pacer import Pacer
from vane_replayer.app.recordings import Recording
from vane_replayer.app.schedule import ScheduledSession, build_schedule
from vane_replayer.app.telemetry_feed import TelemetryFeed
from vane_replayer.domain.chaos import ChaosSettings, Fault, drift_target, ghost_rows
from vane_replayer.domain.events import Event, Upsert
from vane_replayer.domain.progress import Progress
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.ports.dump import DumpReader
from vane_replayer.ports.progress import ProgressStore
from vane_replayer.ports.store import OperationalStore
from vane_replayer.ports.telemetry import TelemetryPublisher
from vane_replayer.ports.time import Clock, Sleeper

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LiveReport:
    """What a live replay did in this run.

    Attributes:
        sessions: Sessions it played, wholly or from a resume point.
        events: Events it applied.
        elapsed_seconds: Wall-clock duration.
        faults: Faulty rows it injected, per fault.
        samples: Telemetry messages it published.

    """

    sessions: int
    events: int
    elapsed_seconds: float
    faults: Mapping[Fault, int] = field(default_factory=dict)
    samples: int = 0


def resume_point(
    progress: Progress | None, schedule: Sequence[ScheduledSession]
) -> tuple[int, int]:
    """Return the index of the first session to play and events already done in it.

    Raises:
        LookupError: the saved position names a session not in the schedule.

    """
    if progress is None:
        return 0, 0
    refs = [session.ref for session in schedule]
    if progress.session_ref not in refs:
        raise LookupError(f"saved progress refers to unknown session {progress.session_ref}")
    index = refs.index(progress.session_ref)
    return (index + 1, 0) if progress.complete else (index, progress.events_done)


class LiveReplay:
    """Replays the live season session by session, resuming where it stopped."""

    def __init__(  # noqa: PLR0913 - one argument per port
        self,
        *,
        reader: DumpReader,
        store: OperationalStore,
        progress: ProgressStore,
        settings: SettingsStore[ReplayerSettings],
        sleeper: Sleeper,
        clock: Clock,
        beat: Callable[[], None] = lambda: None,
        recordings: Mapping[str, Recording] | None = None,
        publisher: TelemetryPublisher | None = None,
    ) -> None:
        """Wire the replay to its ports; ``beat`` signals liveness before each batch.

        ``recordings`` are the downloaded sessions to replay along with the
        season, and ``publisher`` is where their telemetry goes. Without a
        publisher only their database rows are replayed.
        """
        self._beat = beat
        self._recordings = recordings or {}
        self._publisher = publisher
        self._samples = 0
        self._reader = reader
        self._store = store
        self._progress = progress
        self._settings = settings
        self._pacer = Pacer(sleeper)
        self._clock = clock
        self._faults: Counter[Fault] = Counter()
        self._drifted: Table | None = None
        self._drift_known = False

    def run(self) -> LiveReport:
        """Replay the live season to its end.

        ``live_season`` is read once. Speed and idle cap are read from the
        current settings snapshot before each batch of simultaneous events,
        so a reload applies from the next batch on. Progress is saved after
        every batch, and every write is idempotent, so a restart continues
        without duplicating rows.

        Chaos settings are read with the same snapshot. Its decisions depend
        only on the seed and the data, so a resumed replay repeats them. A
        drift column left behind by an interrupted run is reconciled with the
        first batch, and the column is always dropped at the end.

        Raises:
            LookupError: the saved progress names a session that is not in
                the live season.

        """
        started = self._clock.monotonic()
        settings = self._settings.current()
        catalog = Catalog(self._reader)
        load_reference(catalog, BulkWriter(self._store, settings.batch_size, self._beat))
        scope = catalog.scope(lambda year: year == settings.live_season)
        schedule = build_schedule(catalog, scope, self._recordings)
        first, done = resume_point(self._progress.load(), schedule)
        applied = 0
        self._faults.clear()
        self._samples = 0
        for session in schedule[first:]:
            applied += self._play(session, done)
            done = 0
        self._drift(None)
        elapsed = self._clock.monotonic() - started
        return LiveReport(
            len(schedule) - first, applied, elapsed, dict(self._faults), self._samples
        )

    def _play(self, session: ScheduledSession, start: int) -> int:
        total = len(session.events)
        done = start
        feed = self._feed(session, start)
        for at_ms, group in groupby(session.events[start:], key=attrgetter("at_ms")):
            batch = list(group)
            self._beat()
            settings = self._settings.current()
            self._pacer.wait_until(at_ms, settings)
            self._drift(drift_target(settings.chaos, session.ref, done))
            done += len(batch)
            if feed:
                # Delivered before progress moves past it; the last batch takes the rest.
                feed.publish_until(None if done == total else at_ms)
            with self._store.transaction():
                self._apply(batch, settings.chaos)
                self._progress.save(Progress(session.ref, done, complete=done == total))
        if total == 0:
            with self._store.transaction():
                self._progress.save(Progress(session.ref, 0, complete=True))
        if feed:
            self._samples += feed.published
            logger.info("session %s: published %s telemetry messages", session.ref, feed.published)
        return done - start

    def _feed(self, session: ScheduledSession, start: int) -> TelemetryFeed | None:
        """Return the session's telemetry from where the replay resumes, if any."""
        if session.telemetry is None:
            return None
        if self._publisher is None:
            logger.warning("session %s: telemetry is not published without a broker", session.ref)
            return None
        feed = TelemetryFeed(session.telemetry, self._publisher, self._beat)
        if start:
            feed.skip_until(session.events[start - 1].at_ms)
        return feed

    def _drift(self, target: Table | None) -> None:
        if self._drift_known and target == self._drifted:
            return
        self._store.set_drift(target)
        if target != self._drifted:
            logger.info("schema drift: %s", f"column added to {target}" if target else "ended")
        self._drifted, self._drift_known = target, True

    def _apply(self, batch: Sequence[Event], chaos: ChaosSettings) -> None:
        for event in batch:
            if isinstance(event, Upsert):
                self._store.upsert(event.row.table, [event.row])
                self._inject(event, chaos)
            else:
                self._store.update(event.table, event.row_id, event.changes)

    def _inject(self, event: Upsert, chaos: ChaosSettings) -> None:
        for fault, ghost in ghost_rows(event.row, chaos):
            self._store.upsert(ghost.table, [ghost])
            self._faults[fault] += 1
