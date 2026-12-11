"""Fixtures shared by the warehouse tests."""

from pathlib import Path

import pytest

from warehouse.tests_py.bronze import build_events, write_bronze
from warehouse.tests_py.dbt_harness import DbtRun, run_dbt
from warehouse.tests_py.paths import FIXTURE_DIR


@pytest.fixture(scope="session")
def fixture_bronze(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Bronze files for the committed weekend fixture, written once per session."""
    root = tmp_path_factory.mktemp("bronze")
    write_bronze(root, build_events(FIXTURE_DIR))
    return root


@pytest.fixture(scope="session")
def fixture_build(fixture_bronze: Path, tmp_path_factory: pytest.TempPathFactory) -> DbtRun:
    """``dbt build`` over the fixture Bronze files, run once per session."""
    return run_dbt(
        ["build"], bronze_root=fixture_bronze, workdir=tmp_path_factory.mktemp("fixture_build")
    )
