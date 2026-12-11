"""Qualifying marts against the fixture, in every format, derived from the same weekend."""

from dataclasses import replace
from pathlib import Path

import pytest

from warehouse.tests_py.bronze import Event, build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, query, run_dbt
from warehouse.tests_py.fixture_csv import best_lap_ms, driver_names, entries_of
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration


def _positions(session_type: str) -> dict[str, int]:
    return {e["driver"]: int(e["position"]) for e in entries_of(session_type) if e["position"]}


def _knockout_classification(types: tuple[str, str, str]) -> dict[str, int]:
    """Position in the deepest segment each driver reached, from the CSV."""
    result: dict[str, int] = {}
    for session_type in types:
        result.update(_positions(session_type))
    return result


def _by_name(mapping: dict[str, int]) -> dict[str, int]:
    names = driver_names()
    return {names[k]: v for k, v in mapping.items()}


def test_knockout_classification_and_pole(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select driver_name, classification_position, is_pole from gold.mart_qualifying",
    )
    expected = _by_name(_knockout_classification(("Q1", "Q2", "Q3")))
    assert {r[0]: r[1] for r in rows} == expected
    poles = [r[0] for r in rows if r[2]]
    assert poles == [name for name, pos in expected.items() if pos == 1]


def test_knockout_segment_times(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select driver_name, q1_best_ms, q2_best_ms, q3_best_ms, best_time_ms, qualifying_format "
        "from gold.mart_qualifying",
    )
    names = driver_names()
    q1, q2, q3 = (_by_name(best_lap_ms(t)) for t in ("Q1", "Q2", "Q3"))
    assert {r[5] for r in rows} == {"knockout"}
    for name, one, two, three, best, _ in rows:
        assert (one, two, three) == (q1.get(name), q2.get(name), q3.get(name)), name
        assert best == min(t for t in (one, two, three) if t is not None)
    assert len(rows) == len(set(names.values()) & {r[0] for r in rows})


def test_sprint_qualifying_pole_matches_the_fixture(fixture_build: DbtRun) -> None:
    rows = query(
        fixture_build.database,
        "select driver_name, classification_position from gold.mart_sprint_qualifying",
    )
    expected = _by_name(_knockout_classification(("SQ1", "SQ2", "SQ3")))
    assert {r[0]: r[1] for r in rows} == expected


def _retype(events: list[Event], mapping: dict[str, str]) -> list[Event]:
    changed: list[Event] = []
    for event in events:
        if event.table == "sessions" and event.values["type"] in mapping:
            values = {**event.values, "type": mapping[str(event.values["type"])]}
            changed.append(replace(event, op="u", lsn=event.lsn + 100_000, values=values))
    return changed


def _build_variant(root: Path, mapping: dict[str, str]) -> DbtRun:
    events = build_events(FIXTURE_DIR)
    write_bronze(root / "bronze", events)
    write_bronze(root / "bronze", _retype(events, mapping), first_offset=50_000)
    run = run_dbt(
        ["run", "--select", "+mart_qualifying"], bronze_root=root / "bronze", workdir=root / "run"
    )
    assert run.success, run.failures()
    return run


def test_single_session_format(tmp_path: Path) -> None:
    run = _build_variant(tmp_path, {"Q1": "QB", "Q2": "FP1", "Q3": "FP2"})
    rows = query(
        run.database,
        "select driver_name, classification_position, best_time_ms, qualifying_format, q1_best_ms "
        "from gold.mart_qualifying",
    )
    assert {r[3] for r in rows} == {"single_session"}
    assert {r[4] for r in rows} == {None}
    assert {r[0]: r[1] for r in rows} == _by_name(_positions("Q1"))
    assert {r[0]: r[2] for r in rows} == _by_name(best_lap_ms("Q1")) | {
        r[0]: None for r in rows if r[0] not in _by_name(best_lap_ms("Q1"))
    }


def test_aggregate_format_ranks_the_sum_of_two_sessions(tmp_path: Path) -> None:
    run = _build_variant(tmp_path, {"Q1": "QA", "Q2": "QA", "Q3": "FP2"})
    rows = query(
        run.database,
        "select driver_name, classification_position, best_time_ms, qualifying_format "
        "from gold.mart_qualifying",
    )
    assert {r[3] for r in rows} == {"aggregate"}
    first, second = (_by_name(best_lap_ms(t)) for t in ("Q1", "Q2"))
    totals = {n: first[n] + second[n] for n in first if n in second}
    ranked = sorted(totals, key=lambda n: totals[n])
    got = {r[0]: r[1] for r in rows}
    assert {n: got[n] for n in ranked} == {n: i + 1 for i, n in enumerate(ranked)}
    only_one = [n for n in got if n not in totals]
    assert only_one
    assert all(got[n] is None for n in only_one)


@pytest.mark.parametrize("model", ["mart_qualifying", "mart_sprint_qualifying"])
def test_one_row_per_driver(fixture_build: DbtRun, model: str) -> None:
    rows = query(
        fixture_build.database,
        f"select count(*) - count(distinct driver_id) from gold.{model}",
    )
    assert rows[0][0] == 0
