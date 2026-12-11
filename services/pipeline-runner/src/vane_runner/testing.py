"""In-memory fakes of the runner's ports, for tests of code that depends on them."""

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb

from vane_runner.domain.anomaly import SessionLaps
from vane_runner.domain.build import BuildResult
from vane_runner.domain.health import Health
from vane_runner.domain.run_id import format_run_id


class FakeClock:
    """A clock that only moves when told to."""

    def __init__(self, start: datetime | None = None) -> None:
        """Start at ``start`` (default 2026-12-10 10:00 UTC)."""
        self._start = start or datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
        self._elapsed = 0.0

    def advance(self, seconds: float) -> None:
        """Move time forward."""
        self._elapsed += seconds

    def now(self) -> datetime:
        """Return the fake wall-clock time."""
        return self._start + timedelta(seconds=self._elapsed)

    def monotonic(self) -> float:
        """Return seconds since the clock was created."""
        return self._elapsed


class SequenceRunIds:
    """Run ids ``<time>-000001``, ``-000002``, ... one second apart."""

    def __init__(self, start: datetime | None = None) -> None:
        """Start counting from ``start`` (default 2026-12-10 10:00 UTC)."""
        self._start = start or datetime(2026, 12, 10, 10, 0, 0, tzinfo=UTC)
        self._count = 0

    def next_id(self) -> str:
        """Return the next id."""
        self._count += 1
        moment = self._start + timedelta(seconds=self._count)
        return format_run_id(moment, f"{self._count:06x}")


class ScriptedTransformer:
    """Returns or raises the scripted outcomes in order, repeating the last."""

    def __init__(self, *outcomes: BuildResult | Exception) -> None:
        """Script the outcomes; with none, every build succeeds with no rows."""
        self._outcomes = list(outcomes) or [BuildResult(success=True)]
        self.builds = 0
        self.on_build: Callable[[], None] = lambda: None

    def build(self) -> BuildResult:
        """Return the next scripted result."""
        index = min(self.builds, len(self._outcomes) - 1)
        self.builds += 1
        self.on_build()
        outcome = self._outcomes[index]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class RecordingPublisher:
    """Records publishes and prunes; can be made to fail."""

    def __init__(self, directory: Path | None = None) -> None:
        """Report published files as living in ``directory``."""
        self._directory = directory or Path("snapshots")
        self.published: list[str] = []
        self.pruned: list[int] = []
        self.publish_error: Exception | None = None
        self.prune_error: Exception | None = None

    def publish(self, run_id: str) -> Path:
        """Record the publish, or raise the configured error."""
        if self.publish_error:
            raise self.publish_error
        self.published.append(run_id)
        return self._directory / f"gold-{run_id}.duckdb"

    def prune(self, keep: int) -> None:
        """Record the prune, or raise the configured error."""
        if self.prune_error:
            raise self.prune_error
        self.pruned.append(keep)


class MemoryHealthStore:
    """Keeps the health record in memory."""

    def __init__(self, health: Health | None = None) -> None:
        """Start with ``health`` stored."""
        self.health = health
        self.writes: list[Health] = []
        self.write_error: Exception | None = None

    def read(self) -> Health | None:
        """Return the stored record."""
        return self.health

    def write(self, health: Health) -> None:
        """Store the record, or raise the configured error."""
        if self.write_error:
            raise self.write_error
        self.health = health
        self.writes.append(health)


class FixedDlq:
    """Dead-letter counts that are fixed, or an error."""

    def __init__(
        self,
        counts: Mapping[str, int] | None = None,
        error: Exception | None = None,
        *,
        times: Sequence[datetime] = (),
        times_error: Exception | None = None,
    ) -> None:
        """Return ``counts`` and ``times``, or raise the matching error."""
        self._counts = dict(counts or {})
        self._error = error
        self._times = list(times)
        self._times_error = times_error

    def counts(self) -> Mapping[str, int]:
        """Return the counts, or raise."""
        if self._error:
            raise self._error
        return self._counts

    def times(self) -> Sequence[datetime]:
        """Return the times, or raise."""
        if self._times_error:
            raise self._times_error
        return self._times


class FakeLapFeatures:
    """Fixed lap features, or an error."""

    def __init__(
        self, sessions: Sequence[SessionLaps] = (), error: Exception | None = None
    ) -> None:
        """Return ``sessions`` or raise ``error``."""
        self._sessions = list(sessions)
        self._error = error
        self.limits: list[int] = []

    def sessions(self, limit: int) -> Sequence[SessionLaps]:
        """Return the first ``limit`` sessions, or raise."""
        if self._error:
            raise self._error
        self.limits.append(limit)
        return self._sessions[:limit]


class FakeShutdown:
    """A stop request that advances a fake clock while waiting."""

    def __init__(self, clock: FakeClock, *, stop_after_waits: int | None = None) -> None:
        """Optionally request a stop on the ``stop_after_waits``-th wait."""
        self._clock = clock
        self._stop_after_waits = stop_after_waits
        self._requested = False
        self.waits: list[float] = []
        self.on_wait: Callable[[int], None] = lambda _count: None

    @property
    def requested(self) -> bool:
        """Whether a stop has been requested."""
        return self._requested

    def request(self) -> None:
        """Ask to stop."""
        self._requested = True

    def wait(self, timeout: float) -> bool:
        """Record the wait, advance the clock by it and report whether to stop."""
        self.waits.append(timeout)
        self._clock.advance(timeout)
        self.on_wait(len(self.waits))
        if self._stop_after_waits is not None and len(self.waits) >= self._stop_after_waits:
            self._requested = True
        return self._requested


def _manifest_node(name: str, schema: str) -> dict[str, object]:
    return {
        "name": name,
        "alias": name,
        "schema": schema,
        "resource_type": "model",
        "config": {"materialized": "table"},
    }


def make_work_database(
    work_db: Path, manifest: Path, *, rows: int = 3, gold_view: bool = False
) -> None:
    """Write a working database and the dbt manifest that describes it.

    The database has ``silver.stg_x`` and the Gold tables ``gold.dim_a`` and
    ``gold.mart_b`` (and, with ``gold_view``, the Gold view ``gold.v_c``
    that reads from Silver through its fully qualified name, as dbt writes it).
    ``mart_b.n`` always equals the row count of ``dim_a``.
    """
    work_db.parent.mkdir(parents=True, exist_ok=True)
    nodes = {
        "model.p.dim_a": _manifest_node("dim_a", "gold"),
        "model.p.mart_b": _manifest_node("mart_b", "gold"),
        "model.p.stg_x": _manifest_node("stg_x", "silver"),
    }
    with duckdb.connect(str(work_db)) as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS silver; CREATE SCHEMA IF NOT EXISTS gold")
        connection.execute(
            "CREATE OR REPLACE TABLE silver.stg_x AS SELECT range AS id FROM range(?)", [rows]
        )
        connection.execute(
            "CREATE OR REPLACE TABLE gold.dim_a AS SELECT id, 'n' || id AS name FROM silver.stg_x"
        )
        connection.execute(
            "CREATE OR REPLACE TABLE gold.mart_b AS SELECT count(*) AS n FROM silver.stg_x"
        )
        if gold_view:
            view = (
                f'CREATE OR REPLACE VIEW gold.v_c AS SELECT id FROM "{work_db.stem}".silver.stg_x'  # noqa: S608 - fixed test names
            )
            connection.execute(view)
            nodes["model.p.v_c"] = _manifest_node("v_c", "gold")
    manifest.write_text(json.dumps({"nodes": nodes}), encoding="utf-8")
