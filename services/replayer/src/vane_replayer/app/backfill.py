"""Backfill: load reference data and every season before the live one."""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import batched

from vane_config.domain.store import SettingsStore
from vane_replayer.app.catalog import Catalog, Scope
from vane_replayer.domain.rows import Row
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.ports.dump import DumpReader
from vane_replayer.ports.store import OperationalStore
from vane_replayer.ports.time import Clock


@dataclass(frozen=True, slots=True)
class BackfillReport:
    """What a backfill wrote.

    Attributes:
        rows: Rows upserted per table.
        elapsed_seconds: Wall-clock duration.

    """

    rows: dict[Table, int]
    elapsed_seconds: float


class BulkWriter:
    """Upserts rows in chunks and counts them per table."""

    def __init__(
        self,
        store: OperationalStore,
        batch_size: int,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """Write to ``store`` in chunks of ``batch_size`` rows, calling ``beat`` per chunk."""
        self._store = store
        self._batch_size = batch_size
        self._beat = beat
        self.counts: Counter[Table] = Counter()

    def write(self, table: Table, rows: Iterable[Row]) -> None:
        """Upsert ``rows`` into ``table`` in chunks."""
        for chunk in batched(rows, self._batch_size, strict=False):
            self._beat()
            self._store.upsert(table, chunk)
            self.counts[table] += len(chunk)


def load_reference(catalog: Catalog, writer: BulkWriter) -> None:
    """Upsert circuits, drivers and teams, which every season refers to."""
    writer.write(Table.CIRCUITS, catalog.circuit_rows())
    writer.write(Table.DRIVERS, catalog.driver_rows())
    writer.write(Table.TEAMS, catalog.team_rows())


class Backfill:
    """Loads the final state of every season before ``live_season``."""

    def __init__(
        self,
        reader: DumpReader,
        store: OperationalStore,
        settings: SettingsStore[ReplayerSettings],
        clock: Clock,
        beat: Callable[[], None] = lambda: None,
    ) -> None:
        """Wire the backfill to its ports; ``beat`` signals liveness during long loads."""
        self._beat = beat
        self._reader = reader
        self._store = store
        self._settings = settings
        self._clock = clock

    def run(self) -> BackfillReport:
        """Load reference data and the final state of the earlier seasons.

        Settings are pinned once, so a reload during the backfill does not
        change it. Every write is an upsert, so running it again is harmless.
        """
        settings = self._settings.current()
        started = self._clock.monotonic()
        catalog = Catalog(self._reader)
        writer = BulkWriter(self._store, settings.batch_size, self._beat)
        load_reference(catalog, writer)
        scope = catalog.scope(lambda year: year < settings.live_season)
        self._load_seasons(catalog, scope, writer)
        elapsed = self._clock.monotonic() - started
        return BackfillReport(dict(writer.counts), elapsed)

    def _load_seasons(self, catalog: Catalog, scope: Scope, writer: BulkWriter) -> None:
        writer.write(Table.SEASONS, catalog.season_rows(scope))
        writer.write(Table.ROUNDS, catalog.round_rows(scope))
        writer.write(Table.SESSIONS, catalog.session_rows(scope, finished=True))
        writer.write(Table.SESSION_ENTRIES, catalog.entry_rows(scope, is_final=True))
        pit_lap_numbers: dict[str, int] = {}
        numbering = catalog.lap_numbering(scope)
        writer.write(Table.LAPS, catalog.lap_rows(scope, numbering, pit_lap_numbers))
        writer.write(Table.PIT_STOPS, catalog.pit_rows(scope, pit_lap_numbers))
        writer.write(Table.REFERENCE_DRIVER_STANDINGS, catalog.driver_standing_rows(scope))
        writer.write(Table.REFERENCE_TEAM_STANDINGS, catalog.team_standing_rows(scope))
