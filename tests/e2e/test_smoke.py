"""End-to-end smoke test: the whole stack, from the fixture weekend to a Gold snapshot.

``make e2e`` builds the images and starts every service on its own Compose
project, replaying the committed fixture weekend. The expected winner is read
from the fixture's CSV files, so the test states no result of its own.

The fixture holds one round of its season, so the standings reconciliation in
the warehouse is skipped by design; here the standings only have to be there.
"""

import csv
import json
import os
import shutil
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pytest

from tests.compose_support import REPO, compose, isolated_env, require_docker
from vane_runner.snapshots import resolve_current

pytestmark = pytest.mark.e2e

FIXTURE = REPO / "services" / "replayer" / "tests" / "fixtures" / "weekend"
CYCLE_SECONDS = 5
UP_TIMEOUT_SECONDS = 900
REPLAY_TIMEOUT_SECONDS = 300
SNAPSHOT_TIMEOUT_SECONDS = 180
SERVICES = (
    "postgres",
    "redpanda",
    "object-store",
    "bucket-init",
    "debezium-server",
    "replayer",
    "contract-consumer",
    "pipeline-runner",
)


@dataclass(frozen=True)
class Winner:
    """The fixture's Grand Prix winner."""

    driver_name: str
    car_number: int
    season_year: int
    entries: int


@dataclass(frozen=True)
class Deployment:
    """A running stack and the directory its snapshots appear in."""

    run: Callable[..., str]
    snapshots: Path


def _fixture_table(name: str) -> dict[str, dict[str, str]]:
    with (FIXTURE / f"formula_one_{name}.csv").open(newline="", encoding="utf-8") as source:
        return {row["id"]: row for row in csv.DictReader(source)}


def _fixture_winner() -> Winner:
    sessions = _fixture_table("session")
    entries = _fixture_table("sessionentry").values()
    [race] = [session for session in sessions.values() if session["type"] == "R"]
    classified = [entry for entry in entries if entry["session_id"] == race["id"]]
    [first] = [entry for entry in classified if entry["position"] == "1"]
    round_entry = _fixture_table("roundentry")[first["round_entry_id"]]
    team_driver = _fixture_table("teamdriver")[round_entry["team_driver_id"]]
    driver = _fixture_table("driver")[team_driver["driver_id"]]
    season_id = _fixture_table("round")[race["round_id"]]["season_id"]
    return Winner(
        driver_name=f"{driver['forename']} {driver['surname']}",
        car_number=int(round_entry["car_number"]),
        season_year=int(_fixture_table("season")[season_id]["year"]),
        entries=len(classified),
    )


def _write_config(target: Path) -> None:
    """Copy the committed settings, shortening the interval between runner cycles."""
    shutil.copytree(REPO / "config", target)
    runner = target / "pipeline-runner.yaml"
    lines = runner.read_text(encoding="utf-8").splitlines()
    lines = [
        f"interval_seconds: {CYCLE_SECONDS}" if line.startswith("interval_seconds:") else line
        for line in lines
    ]
    runner.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def deployment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Deployment]:
    require_docker()
    workdir = tmp_path_factory.mktemp("e2e")
    snapshots = workdir / "snapshots"
    snapshots.mkdir()
    _write_config(workdir / "config")
    env = isolated_env() | {
        "VANE_REPLAYER_DUMP_DIR": "/fixture",
        "VANE_SNAPSHOT_HOST_DIR": str(snapshots),
        "VANE_CONFIG_HOST_DIR": str(workdir / "config"),
        "VANE_DATA_HOST_DIR": str(workdir),
        "VANE_UID": str(os.getuid()),
        "VANE_GID": str(os.getgid()),
    }
    env_file = workdir / "env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()))
    project = f"vane-e2e-{uuid.uuid4().hex[:8]}"

    def run(*args: str, timeout: int = 60) -> str:
        done = compose(project, env_file, *args, timeout=timeout)
        if done.returncode != 0:
            logs = compose(project, env_file, "logs", "--tail", "80", timeout=60).stdout
            pytest.fail(f"compose {' '.join(args)} failed:\n{done.stderr}\n{logs}")
        return done.stdout

    try:
        run("up", "-d", "--build", "--wait", "--wait-timeout", "600", timeout=UP_TIMEOUT_SECONDS)
        yield Deployment(run=run, snapshots=snapshots)
    finally:
        print(compose(project, env_file, "logs", "--tail", "40", timeout=60).stdout)
        compose(project, env_file, "down", "-v", "--remove-orphans", timeout=180)


def _wait_for[T](what: str, probe: Callable[[], T | None], timeout: float) -> T:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = probe()
        if found is not None:
            return found
        time.sleep(2)
    pytest.fail(f"timed out after {timeout:.0f}s waiting for {what}")


def _replay_finished(deployment: Deployment) -> bool | None:
    marker = "test -f /run/vane/done && echo done || true"
    return True if "done" in deployment.run("exec", "-T", "replayer", "sh", "-c", marker) else None


def _query(snapshots: Path, sql: str, *parameters: object) -> list[tuple[Any, ...]]:
    database = resolve_current(snapshots).database_path
    with duckdb.connect(str(database), read_only=True) as connection:
        return connection.execute(sql, list(parameters)).fetchall()


def _final_snapshot(snapshots: Path, winner: Winner) -> dict[str, Any] | None:
    """Return the health record once the published snapshot holds the final race result."""
    if not (snapshots / "CURRENT").is_file() or not (snapshots / "health.json").is_file():
        return None
    health: dict[str, Any] = json.loads((snapshots / "health.json").read_text(encoding="utf-8"))
    if health["last_attempt"]["status"] != "success":
        return None
    [(final,)] = _query(
        snapshots,
        "select count(*) from mart_race_results where not is_sprint and is_final",
    )
    return health if final == winner.entries else None


def test_the_fixture_weekend_reaches_a_published_gold_snapshot(deployment: Deployment) -> None:
    winner = _fixture_winner()
    _wait_for("the replay to finish", lambda: _replay_finished(deployment), REPLAY_TIMEOUT_SECONDS)

    health = _wait_for(
        "a snapshot with the final race result",
        lambda: _final_snapshot(deployment.snapshots, winner),
        SNAPSHOT_TIMEOUT_SECONDS,
    )

    winners = _query(
        deployment.snapshots,
        "select driver_name, car_number, season_year from mart_race_results where is_win",
    )
    assert winners == [(winner.driver_name, winner.car_number, winner.season_year)]
    for table in ("mart_driver_standings", "mart_team_standings"):
        [(rows,)] = _query(deployment.snapshots, f"select count(*) from {table}")
        assert rows > 0, f"{table} is empty"
    assert health["last_success"] is not None
    assert health["dlq_counts"] == {}

    state = deployment.run("ps", "--format", "{{.Service}} {{.Health}}")
    assert sorted(state.split("\n")[:-1]) == sorted(f"{name} healthy" for name in SERVICES)
