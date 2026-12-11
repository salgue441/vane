import json
import os
import signal
import threading
import time
from pathlib import Path
from typing import Any

import duckdb
import pytest

from vane_runner import main as cli
from vane_runner.snapshots import list_snapshots, resolve_current

pytestmark = pytest.mark.integration

PROJECT = Path(__file__).parents[1] / "fixtures" / "mini_project"


class Workspace:
    """A config directory, a snapshot directory and the mini dbt project."""

    def __init__(self, root: Path) -> None:
        self.snapshots = root / "snapshots"
        self.config = root / "config"
        self.config.mkdir()
        self.env: dict[str, str] = {
            "VANE_SNAPSHOT_DIR": str(self.snapshots),
            "VANE_CONFIG_DIR": str(self.config),
            "VANE_DBT_PROJECT_DIR": str(PROJECT),
        }

    def configure(self, **settings: object) -> None:
        (self.config / "pipeline-runner.yaml").write_text(json.dumps(settings))

    def once(self) -> int:
        return cli.main(["once"], self.env)

    def health(self) -> dict[str, Any]:
        document: dict[str, Any] = json.loads((self.snapshots / "health.json").read_text())
        return document


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path)


def _count(connection: duckdb.DuckDBPyConnection, table: str) -> int:
    row = connection.execute(f'SELECT count(*) FROM "{table}"').fetchone()  # noqa: S608 - names come from SHOW TABLES
    assert row is not None
    return int(row[0])


def snapshot_tables(database: Path) -> dict[str, int]:
    with duckdb.connect(str(database), read_only=True) as connection:
        names = [row[0] for row in connection.execute("SHOW TABLES").fetchall()]
        return {n: _count(connection, n) for n in names}


def test_a_green_cycle_publishes_exactly_the_gold_models(workspace: Workspace) -> None:
    workspace.configure()

    assert workspace.once() == 0

    ref = resolve_current(workspace.snapshots)
    assert snapshot_tables(ref.database_path) == {"dim_things": 3, "mart_totals": 1}
    assert "mini" in ref.manifest_path.read_text()


def test_health_after_a_green_cycle_matches_the_snapshot(workspace: Workspace) -> None:
    workspace.configure()
    workspace.once()

    ref = resolve_current(workspace.snapshots)
    health = workspace.health()

    assert health["row_counts"] == snapshot_tables(ref.database_path)
    assert health["last_attempt"]["status"] == "success"
    assert health["last_attempt"]["run_id"] == ref.run_id
    assert health["last_success"]["run_id"] == ref.run_id
    assert health["dlq_counts"] == {}


def test_a_failing_test_publishes_nothing_and_keeps_the_last_success(workspace: Workspace) -> None:
    workspace.configure()
    assert workspace.once() == 0
    before = resolve_current(workspace.snapshots)
    files_before = sorted(p.name for p in workspace.snapshots.iterdir() if p.is_file())

    workspace.configure(dbt_vars={"fail_test": True})
    assert workspace.once() == 1

    assert resolve_current(workspace.snapshots) == before
    assert sorted(p.name for p in workspace.snapshots.iterdir() if p.is_file()) == files_before
    health = workspace.health()
    assert health["last_attempt"]["status"] == "failed"
    assert "assert_switchable_failure" in health["last_attempt"]["error"]
    assert health["last_success"]["run_id"] == before.run_id
    assert health["row_counts"] == {"dim_things": 3, "mart_totals": 1}


def test_a_first_cycle_that_fails_leaves_nothing_published(workspace: Workspace) -> None:
    workspace.configure(dbt_vars={"fail_test": True})

    assert workspace.once() == 1

    assert not (workspace.snapshots / "CURRENT").exists()
    assert list_snapshots(workspace.snapshots) == []
    assert workspace.health()["last_success"] is None


def test_a_gold_schema_without_models_fails_the_cycle(workspace: Workspace) -> None:
    workspace.configure(gold_schema="nothing_here")

    assert workspace.once() == 1

    assert "no models" in str(workspace.health()["last_attempt"])


def test_retention_keeps_the_newest_snapshots_over_several_cycles(workspace: Workspace) -> None:
    workspace.configure(keep_snapshots=2)

    for _ in range(4):
        assert workspace.once() == 0

    kept = [ref.run_id for ref in list_snapshots(workspace.snapshots)]
    assert len(kept) == 2
    assert kept == sorted(kept)
    assert resolve_current(workspace.snapshots).run_id == kept[-1]
    manifests = sorted(p.name for p in workspace.snapshots.glob("manifest-*.json"))
    assert manifests == [f"manifest-{run_id}.json" for run_id in kept]


def test_run_stops_with_status_zero_on_sigterm_after_finishing_its_cycle(
    workspace: Workspace,
) -> None:
    workspace.configure(interval_seconds=3600)

    def stop_after_first_cycle() -> None:
        deadline = time.monotonic() + 60
        while not (workspace.snapshots / "health.json").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)

    stopper = threading.Thread(target=stop_after_first_cycle)
    stopper.start()
    try:
        status = cli.main(["run"], workspace.env)
    finally:
        stopper.join()

    assert status == 0
    assert workspace.health()["last_attempt"]["status"] == "success"
    assert len(list_snapshots(workspace.snapshots)) == 1
