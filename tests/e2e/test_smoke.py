"""End-to-end smoke test: the whole stack, from the fixture weekend to a Gold snapshot.

``make e2e`` builds the images and starts every service on its own Compose
project, replaying the committed fixture weekend. The expected winner is read
from the fixture's CSV files, so the test states no result of its own.

A synthetic OpenF1 recording of the race goes through both telemetry routes:
stints through the database, car samples straight to the broker.

The fixture holds one round of its season, so the standings reconciliation in
the warehouse is skipped by design; here the standings only have to be there.
"""

import csv
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.compose_support import REPO
from tests.e2e.stack import (
    REPLAY_TIMEOUT_SECONDS,
    SNAPSHOT_TIMEOUT_SECONDS,
    Deployment,
    deployed,
    query,
    read_health,
    replay_finished,
    wait_for,
)

pytestmark = pytest.mark.e2e

FIXTURE = REPO / "services" / "replayer" / "tests" / "fixtures" / "weekend"
# The synthetic recording: three stints, and two cars over five laps.
STINTS = 3
TELEMETRY_LAPS = 10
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


@pytest.fixture(scope="module")
def deployment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Deployment]:
    with deployed(tmp_path_factory.mktemp("e2e"), telemetry=True) as stack:
        yield stack


def _final_snapshot(snapshots: Path, winner: Winner) -> dict[str, Any] | None:
    """Return the health record once the published snapshot holds the final race result."""
    health = read_health(snapshots)
    if health is None or health["last_attempt"]["status"] != "success":
        return None
    [(final,)] = query(
        snapshots,
        "select count(*) from mart_race_results where not is_sprint and is_final",
    )
    [(telemetry_laps,)] = query(snapshots, "select count(*) from mart_telemetry_laps")
    return health if final == winner.entries and telemetry_laps == TELEMETRY_LAPS else None


def test_the_fixture_weekend_reaches_a_published_gold_snapshot(deployment: Deployment) -> None:
    winner = _fixture_winner()
    wait_for("the replay to finish", lambda: replay_finished(deployment), REPLAY_TIMEOUT_SECONDS)

    health = wait_for(
        "a snapshot with the final race result",
        lambda: _final_snapshot(deployment.snapshots, winner),
        SNAPSHOT_TIMEOUT_SECONDS,
    )

    winners = query(
        deployment.snapshots,
        "select driver_name, car_number, season_year from mart_race_results where is_win",
    )
    assert winners == [(winner.driver_name, winner.car_number, winner.season_year)]
    for table in ("mart_driver_standings", "mart_team_standings"):
        [(rows,)] = query(deployment.snapshots, f"select count(*) from {table}")
        assert rows > 0, f"{table} is empty"
    [(stints,)] = query(deployment.snapshots, "select count(*) from mart_stints")
    assert stints == STINTS
    assert health["last_success"] is not None
    assert health["dlq_counts"] == {}

    state = deployment.run("ps", "--format", "{{.Service}} {{.Health}}")
    assert sorted(state.split("\n")[:-1]) == sorted(f"{name} healthy" for name in SERVICES)
