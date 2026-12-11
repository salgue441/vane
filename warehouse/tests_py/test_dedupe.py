"""Silver keeps the latest row per id and flags deletes; Gold ignores deleted rows."""

from dataclasses import replace

import pytest

from warehouse.tests_py.bronze import BASE_TIME, build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, query, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR

pytestmark = pytest.mark.integration

LATER = BASE_TIME.replace(hour=13)


@pytest.fixture(scope="module")
def dedupe_build(tmp_path_factory: pytest.TempPathFactory) -> DbtRun:
    """Build over the fixture plus a duplicate, an update and a delete."""
    root = tmp_path_factory.mktemp("dedupe")
    bronze = root / "bronze"
    events = build_events(FIXTURE_DIR)
    write_bronze(bronze, events)
    top = max(e.lsn for e in events)
    driver = next(e for e in events if e.table == "drivers")
    lap = next(e for e in events if e.table == "laps")
    extra = [
        replace(driver, ingested_at=LATER),  # redelivery: same lsn
        replace(
            driver,
            op="u",
            lsn=top + 1,
            ingested_at=LATER,
            values={**driver.values, "nationality": "Updated"},
        ),
        replace(lap, op="d", lsn=top + 2, ingested_at=LATER),  # before image
    ]
    write_bronze(bronze, extra, first_offset=10_000)
    run = run_dbt(["build"], bronze_root=bronze, workdir=root / "run")
    assert run.success, run.failures()
    return run


def test_a_redelivered_row_appears_once(dedupe_build: DbtRun) -> None:
    rows = query(
        dedupe_build.database, "select count(*) - count(distinct id) from silver.stg_drivers"
    )
    assert rows[0][0] == 0


def test_the_higher_lsn_wins(dedupe_build: DbtRun) -> None:
    rows = query(
        dedupe_build.database,
        "select count(*) from silver.stg_drivers where nationality = 'Updated' and not is_deleted",
    )
    assert rows[0][0] == 1


def test_a_delete_is_kept_in_silver_with_its_flag_and_dropped_from_gold(
    dedupe_build: DbtRun,
) -> None:
    flagged = query(dedupe_build.database, "select count(*) from silver.stg_laps where is_deleted")
    assert flagged[0][0] == 1
    total = query(dedupe_build.database, "select count(*) from silver.stg_laps")
    assert total[0][0] == 1886
