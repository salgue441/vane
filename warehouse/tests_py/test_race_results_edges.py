"""Edge cases of the DNF, pit-lane and positions_gained rules, on edited fixture rows."""

from dataclasses import replace

import pytest

from warehouse.tests_py.bronze import Event, build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, query, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration

CASES = {
    # status, is_classified, grid, position -> expected is_dnf, positions_gained
    "lapped_unclassified": ("lapped", False, 5, 12, True, -7),
    "unknown_status_classified": (None, True, 5, 4, False, 1),
    "unknown_status_unclassified": (None, False, 5, 15, True, -10),
    "unknown_everything": (None, None, 5, 9, None, -4),
    "pit_lane_start": ("finished", True, 0, 8, False, None),
    "no_position": ("disqualified", False, 5, None, True, None),
}


@pytest.fixture(scope="module")
def edge_build(tmp_path_factory: pytest.TempPathFactory) -> tuple[DbtRun, dict[str, str]]:
    """Build with some race entries rewritten; return the run and case-to-result-id map."""
    root = tmp_path_factory.mktemp("edges")
    events = build_events(FIXTURE_DIR)
    race = next(e for e in events if e.table == "sessions" and e.values["type"] == "R")
    entries = [
        e
        for e in events
        if e.table == "session_entries" and e.values["session_id"] == race.values["id"]
    ]
    edited: dict[str, str] = {}
    changed: list[Event] = []
    for (name, case), entry in zip(CASES.items(), entries[-len(CASES) :], strict=True):
        status, classified, grid, position, *_ = case
        values = {
            **entry.values,
            "status": status,
            "is_classified": classified,
            "grid": grid,
            "position": position,
        }
        edited[name] = str(entry.values["id"])
        changed.append(replace(entry, op="u", lsn=entry.lsn + 100_000, values=values))
    write_bronze(root / "bronze", events)
    write_bronze(root / "bronze", changed, first_offset=50_000)
    run = run_dbt(
        ["run", "--select", "+mart_race_results"],
        bronze_root=root / "bronze",
        workdir=root / "run",
    )
    assert run.success, run.failures()
    return run, edited


@pytest.mark.parametrize("name", list(CASES))
def test_dnf_and_positions_gained(edge_build: tuple[DbtRun, dict[str, str]], name: str) -> None:
    run, edited = edge_build
    *_, expected_dnf, expected_gain = CASES[name]
    rows = query(
        run.database,
        "select is_dnf, positions_gained from gold.mart_race_results "
        f"where result_id = '{edited[name]}'",
    )
    assert rows == [(expected_dnf, expected_gain)]
