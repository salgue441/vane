import threading
from pathlib import Path

import duckdb
import pytest

from vane_runner.adapters.duckdb_publisher import DuckDbPublisher
from vane_runner.domain.run_id import format_run_id
from vane_runner.snapshots import SnapshotError, resolve_current
from vane_runner.testing import FakeClock, make_work_database

pytestmark = pytest.mark.integration

PUBLISHES = 40
READERS = 4


def read_consistently(snapshot_dir: Path) -> str:
    """Resolve CURRENT, open the named file read-only and check it is whole."""
    ref = resolve_current(snapshot_dir)
    with duckdb.connect(str(ref.database_path), read_only=True) as connection:
        names = {row[0] for row in connection.execute("SHOW TABLES").fetchall()}
        if names != {"dim_a", "mart_b"}:
            raise AssertionError(f"{ref.run_id}: partial table set {sorted(names)}")
        rows = connection.execute("SELECT count(*) FROM dim_a").fetchone()
        total = connection.execute("SELECT n FROM mart_b").fetchone()
        if rows != total:
            raise AssertionError(f"{ref.run_id}: dim_a has {rows}, mart_b says {total}")
    if not ref.manifest_path.is_file():
        raise AssertionError(f"{ref.run_id}: manifest is missing")
    return ref.run_id


def test_readers_never_see_a_partial_snapshot_while_publishing(tmp_path: Path) -> None:
    snapshots = tmp_path / "snapshots"
    work_db, manifest = tmp_path / "work.duckdb", tmp_path / "manifest.json"
    publisher = DuckDbPublisher(snapshots, work_db, manifest, "gold")
    clock = FakeClock()
    make_work_database(work_db, manifest, rows=1)
    publisher.publish(format_run_id(clock.now(), "000000"))

    done = threading.Event()
    failures: list[BaseException] = []
    seen: set[str] = set()

    def read_forever() -> None:
        try:
            while not done.is_set():
                seen.add(read_consistently(snapshots))
        except (AssertionError, duckdb.Error, SnapshotError, OSError) as error:
            failures.append(error)

    readers = [threading.Thread(target=read_forever) for _ in range(READERS)]
    for reader in readers:
        reader.start()
    try:
        for index in range(1, PUBLISHES + 1):
            clock.advance(1)
            make_work_database(work_db, manifest, rows=index + 1)
            publisher.publish(format_run_id(clock.now(), f"{index:06x}"))
    finally:
        done.set()
        for reader in readers:
            reader.join()

    assert failures == []
    assert len(seen) > 1
