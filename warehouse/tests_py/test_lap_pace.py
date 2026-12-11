"""mart_lap_pace against an independent implementation of the clean-lap rule."""

import statistics
from collections import defaultdict
from dataclasses import dataclass, field

from warehouse.tests_py.dbt_harness import DbtRun, query
from warehouse.tests_py.fixture_csv import driver_names, entries_of, lap_ms, read_table

NEUTRALISED_RATIO = 1.10
SLOW_RATIO = 1.10


@dataclass
class Expected:
    """What the rule yields for one entry."""

    total: int = 0
    times: list[int] = field(default_factory=list)
    clean: list[int] = field(default_factory=list)


def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def _oracle(session_type: str) -> dict[str, Expected]:
    entries = {e["id"]: e for e in entries_of(session_type)}
    lap_numbers = {lap["id"]: int(lap["number"]) for lap in read_table("lap")}
    pits: dict[str, set[int]] = defaultdict(set)
    for stop in read_table("pitstop"):
        if stop["session_entry_id"] in entries:
            number = lap_numbers[stop["lap_id"]]
            pits[stop["session_entry_id"]].update({number, number + 1})
    laps = [lap for lap in read_table("lap") if lap["session_entry_id"] in entries]
    result = {entry_id: Expected() for entry_id in entries}
    valid: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for lap in laps:
        result[lap["session_entry_id"]].total += 1
        if lap["time"] and lap["is_deleted"] != "t" and lap_ms(lap["time"]) > 0:
            number, time = int(lap["number"]), lap_ms(lap["time"])
            valid[lap["session_entry_id"]].append((number, time))
            result[lap["session_entry_id"]].times.append(time)
    by_lap: dict[int, list[int]] = defaultdict(list)
    for timed in valid.values():
        for number, time in timed:
            if number > 1:
                by_lap[number].append(time)
    field_median = {n: statistics.median(ts) for n, ts in by_lap.items()}
    typical = statistics.median(field_median.values())
    neutral = {n for n, m in field_median.items() if m > NEUTRALISED_RATIO * typical}
    for entry_id, timed in valid.items():
        kept = [t for n, t in timed if n > 1 and n not in pits[entry_id] and n not in neutral]
        if not kept:
            continue
        median = statistics.median(kept)
        result[entry_id].clean = [t for t in kept if t <= SLOW_RATIO * median]
    return result


def test_pace_matches_the_independent_rule(fixture_build: DbtRun) -> None:
    names = driver_names()
    rows = query(
        fixture_build.database,
        "select session_type, driver_name, total_laps, fastest_lap_ms, clean_lap_count, "
        "race_pace_ms, consistency_ms from gold.mart_lap_pace",
    )
    got = {(r[0], r[1]): r[2:] for r in rows}
    for session_type in ("R", "SR"):
        for entry_id, expected in _oracle(session_type).items():
            if not expected.total:
                continue
            entry = next(e for e in entries_of(session_type) if e["id"] == entry_id)
            clean = expected.clean
            pace = _round_half_up(statistics.median(clean)) if clean else None
            iqr = None
            if len(clean) >= 5:
                q = statistics.quantiles(clean, n=4, method="inclusive")
                iqr = _round_half_up(q[2] - q[0])
            want = (
                expected.total,
                min(expected.times) if expected.times else None,
                len(clean),
                pace,
                iqr,
            )
            assert got[(session_type, names[entry["driver"]])] == want, (session_type, entry_id)


def test_one_row_per_entry_with_laps(fixture_build: DbtRun) -> None:
    rows = query(fixture_build.database, "select count(*) from gold.mart_lap_pace")
    with_laps = {lap["session_entry_id"] for lap in read_table("lap")}
    entry_ids = {e["id"] for t in ("R", "SR") for e in entries_of(t)}
    assert rows[0][0] == len(with_laps & entry_ids)


def test_the_first_lap_and_pit_laps_are_not_clean(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select max(clean_lap_count - (total_laps - 1)) from gold.mart_lap_pace",
    )
    assert rows[0][0] <= 0
