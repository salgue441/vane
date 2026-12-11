"""The runner's lap scoring against the real Silver models of the fixture weekend."""

import pytest

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_runner.adapters.duckdb_laps import DuckDbLapFeatures
from vane_runner.domain.anomaly import score_laps
from warehouse.tests_py.dbt_harness import DbtRun, release_database

pytestmark = pytest.mark.integration


def test_the_fixture_race_and_sprint_are_scored(fixture_build: DbtRun) -> None:
    release_database()

    sessions = DuckDbLapFeatures(fixture_build.database).sessions(20)
    scored = score_laps(sessions, 0.1, lambda: IsolationForestDetector(random_state=0))

    assert {s.session_type for s in scored.sessions} == {"R", "SR"}
    for session in scored.sessions:
        print(session)
        assert 0 < session.anomalous_share < 0.5
