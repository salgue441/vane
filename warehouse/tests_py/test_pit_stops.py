"""mart_pit_stops against the fixture's pit stop table."""

import statistics
from collections import defaultdict

import pytest

from warehouse.tests_py.dbt_harness import DbtRun, query
from warehouse.tests_py.fixture_csv import entries_of, lap_ms, read_table

pytestmark = pytest.mark.integration

LONG_STOP_MS = 60_000


def test_stops_aggregate_per_team(fixture_build: DbtRun) -> None:
    entries = {e["id"]: e for e in entries_of("R")}
    team_names = {t["id"]: t["name"] for t in read_table("team")}
    team_of_driver = {td["id"]: td["team_id"] for td in read_table("teamdriver")}
    round_entries = {r["id"]: r["team_driver_id"] for r in read_table("roundentry")}
    durations: dict[str, list[int]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    for stop in read_table("pitstop"):
        entry = entries.get(stop["session_entry_id"])
        if entry is None:
            continue
        team = team_names[team_of_driver[round_entries[entry["round_entry_id"]]]]
        counts[team] += 1
        if stop["duration"]:
            durations[team].append(lap_ms(stop["duration"]))
    rows = query(
        fixture_build.database,
        "select team_name, stop_count, timed_stop_count, median_duration_ms, "
        "fastest_duration_ms, long_stop_count from gold.mart_pit_stops",
    )
    got = {r[0]: r[1:] for r in rows}
    assert set(got) == set(counts)
    for team, count in counts.items():
        times = durations[team]
        want = (
            count,
            len(times),
            int(statistics.median(times) + 0.5) if times else None,
            min(times) if times else None,
            sum(1 for t in times if t > LONG_STOP_MS),
        )
        assert got[team] == want, team
