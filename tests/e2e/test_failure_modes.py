"""The whole stack with a dirty source: bad rows, a drifting schema and a failing test.

The replayer runs with every fault switched on and a column added to
``pit_stops`` for the whole replay. What must hold:

1. every fault lands in the dead-letter queue under its own reason, while the
   rest of the data reaches Gold as complete as without chaos;
2. only the drifted table is quarantined for drift, and ``dlq-replay`` brings
   it back, once, after the column is gone;
3. ``health.json`` and the metrics show what happened;
4. a failing dbt test publishes nothing, and the pipeline recovers.
"""

import json
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest
from warehouse.tests_py.bronze import build_events
from warehouse.tests_py.paths import FIXTURE_DIR

from tests.e2e.stack import (
    CYCLE_SECONDS,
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

CHAOS = {
    "seed": 7,
    "non_positive_lap_time_rate": 0.02,
    "null_reference_rate": 0.1,
    "unknown_status_rate": 0.1,
    "lap_number_rate": 0.02,
    "schema_drift": {"rate": 1.0, "table": "pit_stops"},
}
REASONS = {
    "non_positive_duration",
    "null_reference",
    "unknown_value",
    "duplicate_lap_number",
    "out_of_order_lap_number",
    "unknown_field",
}


@pytest.fixture(scope="module")
def deployment(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Deployment]:
    with deployed(
        tmp_path_factory.mktemp("chaos"),
        profiles=("observability",),
        replayer={"chaos": CHAOS},
    ) as stack:
        yield stack


class Expected:
    """What the fixture holds, mapped the way the replayer maps it, without chaos."""

    def __init__(self) -> None:
        events = build_events(FIXTURE_DIR)
        rows = {
            name: [e.values for e in events if e.table == name]
            for name in ("sessions", "session_entries", "laps", "pit_stops")
        }
        races = {s["id"] for s in rows["sessions"] if s["type"] in ("R", "SR")}
        grands_prix = {s["id"] for s in rows["sessions"] if s["type"] == "R"}
        entries = {e["id"] for e in rows["session_entries"] if e["session_id"] in races}
        main = {e["id"] for e in rows["session_entries"] if e["session_id"] in grands_prix}
        self.race_laps = sum(1 for lap in rows["laps"] if lap["session_entry_id"] in entries)
        self.pit_stops = len(rows["pit_stops"])
        self.race_stops = sum(1 for p in rows["pit_stops"] if p["session_entry_id"] in main)
        self.race_entries = len(main)


def _published(deployment: Deployment, expected: Expected) -> dict[str, Any] | None:
    """Return the health record once a green snapshot holds the final result and all faults."""
    health = read_health(deployment.snapshots)
    if health is None or health["last_attempt"]["status"] != "success":
        return None
    if set(health["dlq_counts"]) != REASONS:
        return None
    if health["dlq_counts"]["unknown_field"] != expected.pit_stops:
        return None
    [(final, laps)] = query(
        deployment.snapshots,
        "select (select count(*) from mart_race_results where not is_sprint and is_final), "
        "(select sum(total_laps) from mart_lap_pace)",
    )
    return health if (final, laps) == (expected.race_entries, expected.race_laps) else None


def _race_stops(deployment: Deployment) -> int:
    [(stops,)] = query(
        deployment.snapshots, "select coalesce(sum(stop_count), 0) from mart_pit_stops"
    )
    return int(stops)


def _get(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 - loopback http
        return json.load(response)


def _metric(deployment: Deployment, expression: str) -> list[dict[str, Any]]:
    port = deployment.env["VANE_PROMETHEUS_PORT"]
    encoded = urllib.parse.urlencode({"query": expression})
    found: list[dict[str, Any]] = _get(f"http://127.0.0.1:{port}/api/v1/query?{encoded}")["data"][
        "result"
    ]
    return found


def _dlq_replay(deployment: Deployment) -> str:
    return deployment.run(
        "exec",
        "-T",
        "contract-consumer",
        "vane-consumer",
        "dlq-replay",
        "--drop-column",
        "pit_stops.chaos_drift",
        timeout=180,
    )


def _sql(deployment: Deployment, statement: str) -> None:
    user, database = deployment.env["VANE_PG_USER"], deployment.env["VANE_PG_DB"]
    deployment.run("exec", "-T", "postgres", "psql", "-U", user, "-d", database, "-c", statement)


def test_faults_are_quarantined_by_reason_while_the_rest_keeps_flowing(
    deployment: Deployment,
) -> None:
    expected = Expected()
    wait_for("the replay to finish", lambda: replay_finished(deployment), REPLAY_TIMEOUT_SECONDS)

    health = wait_for(
        "a green snapshot with every fault counted",
        lambda: _published(deployment, expected),
        SNAPSHOT_TIMEOUT_SECONDS,
    )

    print("dlq_counts:", json.dumps(health["dlq_counts"], sort_keys=True))
    assert _race_stops(deployment) == 0, "the drifted table must not have landed"
    drifted = wait_for(
        "the quarantine metrics to be scraped",
        lambda: (
            _metric(
                deployment,
                'sum by (stream) (vane_consumer_events_quarantined_total{reason="unknown_field"})',
            )
            or None
        ),
        60,
    )
    assert [r["metric"]["stream"] for r in drifted] == ["pit_stops"]
    assert int(drifted[0]["value"][1]) >= expected.pit_stops  # counts deliveries


def test_health_shows_the_dead_letter_burst_and_the_unusual_laps(deployment: Deployment) -> None:
    health = read_health(deployment.snapshots)
    assert health is not None
    rate = health["dlq_rate"]
    assert sum(b["count"] for b in rate["series"]) == sum(health["dlq_counts"].values())
    assert rate["spike"]
    assert rate["max_zscore"] > rate["zscore_threshold"]
    sessions = health["lap_anomalies"]["sessions"]
    assert {s["session_type"] for s in sessions} == {"R", "SR"}
    assert all(0 < s["anomalous_share"] < 0.5 for s in sessions)
    print("max_zscore:", round(rate["max_zscore"], 1))
    print("lap_anomalies:", json.dumps(sessions[0]))


def test_dlq_replay_recovers_the_drifted_table_exactly_once(deployment: Deployment) -> None:
    expected = Expected()

    first = _dlq_replay(deployment)
    second = _dlq_replay(deployment)

    print(first, second, sep="\n")
    assert f"landed: pit_stops={expected.pit_stops}" in first.splitlines()
    assert "landed: none" in second.splitlines()
    assert f"already landed: pit_stops={expected.pit_stops}" in second.splitlines()
    wait_for(
        "a snapshot with the recovered pit stops",
        lambda: True if _race_stops(deployment) == expected.race_stops else None,
        SNAPSHOT_TIMEOUT_SECONDS,
    )
    health = read_health(deployment.snapshots)
    assert health is not None
    assert health["dlq_counts"]["unknown_field"] == expected.pit_stops, "the queue is kept"


def test_a_failing_dbt_test_publishes_nothing_until_it_passes_again(
    deployment: Deployment,
) -> None:
    set_runner_up = (
        "update f1.session_entries e set position = {new} from f1.sessions s "
        "where e.session_id = s.id and s.type = 'R' and e.position = {old} "
        "and e.source_ref not like 'chaos:%'"
    )
    # A second winner with a different time: valid for every contract, wrong as data.
    _sql(
        deployment,
        "create table public.runner_up as select e.id from f1.session_entries e "
        "join f1.sessions s on e.session_id = s.id "
        "where s.type = 'R' and e.position = 2 and e.source_ref not like 'chaos:%'",
    )
    _sql(deployment, set_runner_up.format(new=1, old=2))

    def failed() -> dict[str, Any] | None:
        health = read_health(deployment.snapshots)
        return health if health and health["last_attempt"]["status"] == "failed" else None

    broken = wait_for("a failed cycle", failed, SNAPSHOT_TIMEOUT_SECONDS)
    current = (deployment.snapshots / "CURRENT").read_text(encoding="utf-8").strip()
    print("error:", broken["last_attempt"]["error"])
    assert "one_win_per_finished_race" in broken["last_attempt"]["error"]
    assert broken["last_success"]["run_id"] == current
    again = wait_for(
        "another failed cycle",
        lambda: h if (h := failed()) and h["last_attempt"] != broken["last_attempt"] else None,
        SNAPSHOT_TIMEOUT_SECONDS + CYCLE_SECONDS,
    )
    assert (deployment.snapshots / "CURRENT").read_text(encoding="utf-8").strip() == current
    assert again["last_success"]["run_id"] == current
    [(winners,)] = query(
        deployment.snapshots, "select count(*) from mart_race_results where is_win"
    )
    assert winners == 1

    _sql(
        deployment,
        "update f1.session_entries set position = 2 where id in (select id from public.runner_up)",
    )

    def recovered() -> bool | None:
        health = read_health(deployment.snapshots)
        if health is None or health["last_attempt"]["status"] != "success":
            return None
        return True if health["last_success"]["run_id"] != current else None

    wait_for("a new snapshot", recovered, SNAPSHOT_TIMEOUT_SECONDS)


def test_prometheus_and_grafana_show_the_pipeline(deployment: Deployment) -> None:
    up = _metric(deployment, "up")
    assert {r["metric"]["job"]: r["value"][1] for r in up} == {
        "contract-consumer": "1",
        "pipeline-runner": "1",
    }
    cycles = _metric(deployment, "sum by (outcome) (vane_runner_cycles_total)")
    assert {r["metric"]["outcome"] for r in cycles} == {"success", "failed"}
    [age] = _metric(deployment, "vane_runner_snapshot_age_seconds")
    assert float(age["value"][1]) >= 0
    grafana = f"http://127.0.0.1:{deployment.env['VANE_GRAFANA_PORT']}"
    dashboard = _get(f"{grafana}/api/dashboards/uid/vane-pipeline")["dashboard"]
    assert dashboard["title"] == "Vane pipeline"
    datasource = _get(f"{grafana}/api/datasources/proxy/uid/vane-prometheus/api/v1/query?query=up")
    assert datasource["status"] == "success"
