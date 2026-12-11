"""Singular invariants hold on the fixture and fail on deliberately corrupted Bronze."""

from dataclasses import replace
from pathlib import Path

import pytest

from warehouse.tests_py.bronze import build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration


def test_the_fixture_build_passes_every_test(fixture_build: DbtRun) -> None:
    assert fixture_build.success, fixture_build.failures()


def test_two_winners_with_different_times_fail_the_build(tmp_path: Path) -> None:
    events = build_events(FIXTURE_DIR)
    race = next(e for e in events if e.table == "sessions" and e.values["type"] == "R")
    entries = [
        e
        for e in events
        if e.table == "session_entries" and e.values["session_id"] == race.values["id"]
    ]
    second = next(e for e in entries if e.values["position"] == 2)
    corrupted = replace(
        second, op="u", lsn=second.lsn + 100_000, values={**second.values, "position": 1}
    )
    write_bronze(tmp_path / "bronze", events)
    write_bronze(tmp_path / "bronze", [corrupted], first_offset=50_000)
    run = run_dbt(["build"], bronze_root=tmp_path / "bronze", workdir=tmp_path / "run")
    assert not run.success
    assert any("one_win_per_finished_race" in failure for failure in run.failures())


def test_a_race_without_a_winner_fails_the_build(tmp_path: Path) -> None:
    events = build_events(FIXTURE_DIR)
    race = next(e for e in events if e.table == "sessions" and e.values["type"] == "R")
    winner = next(
        e
        for e in events
        if e.table == "session_entries"
        and e.values["session_id"] == race.values["id"]
        and e.values["position"] == 1
    )
    corrupted = replace(
        winner, op="u", lsn=winner.lsn + 100_000, values={**winner.values, "position": 99}
    )
    write_bronze(tmp_path / "bronze", events)
    write_bronze(tmp_path / "bronze", [corrupted], first_offset=50_000)
    run = run_dbt(["build"], bronze_root=tmp_path / "bronze", workdir=tmp_path / "run")
    assert not run.success
    assert any("one_win_per_finished_race" in failure for failure in run.failures())
