from pathlib import Path

import duckdb
import pytest

from vane_runner.adapters.dbt_runner import DbtRunnerInvoker
from vane_runner.adapters.dbt_transformer import DbtConfig, DbtTransformer

pytestmark = pytest.mark.integration

PROJECT = Path(__file__).parents[1] / "fixtures" / "mini_project"


def transformer(tmp_path: Path, *, fail: bool = False, project: Path = PROJECT) -> DbtTransformer:
    config = DbtConfig(
        project_dir=project,
        profiles_dir=project,
        work_dir=tmp_path / "work",
        gold_schema="gold",
        variables={"fail_test": fail},
    )
    return DbtTransformer(config, DbtRunnerInvoker())


def test_a_green_build_counts_the_gold_models(tmp_path: Path) -> None:
    result = transformer(tmp_path).build()

    assert result.error is None
    assert result.success
    assert dict(result.row_counts) == {"dim_things": 3, "mart_totals": 1}


def test_the_working_database_is_not_locked_after_a_build(tmp_path: Path) -> None:
    transformer(tmp_path).build()

    with duckdb.connect(str(tmp_path / "work" / "work.duckdb")) as writer:
        writer.execute("CREATE TABLE probe AS SELECT 1")


def test_a_failing_test_fails_the_build_and_names_the_test(tmp_path: Path) -> None:
    result = transformer(tmp_path, fail=True).build()

    assert not result.success
    assert result.error is not None
    assert "assert_switchable_failure" in result.error
    assert dict(result.row_counts) == {}


def test_a_failed_build_leaves_the_database_unlocked_too(tmp_path: Path) -> None:
    transformer(tmp_path, fail=True).build()

    with duckdb.connect(str(tmp_path / "work" / "work.duckdb")) as writer:
        writer.execute("CREATE TABLE probe AS SELECT 1")


def test_consecutive_builds_work_in_one_process(tmp_path: Path) -> None:
    subject = transformer(tmp_path)

    first = subject.build()
    second = subject.build()

    assert first.success
    assert second.success


def test_a_green_build_follows_a_red_one(tmp_path: Path) -> None:
    assert not transformer(tmp_path, fail=True).build().success

    assert transformer(tmp_path).build().success


def test_a_missing_project_is_a_failed_build_not_an_exception(tmp_path: Path) -> None:
    result = transformer(tmp_path, project=tmp_path / "nowhere").build()

    assert not result.success
    assert result.error


def test_dbt_leaves_the_project_directory_untouched(tmp_path: Path) -> None:
    before = sorted(p.relative_to(PROJECT) for p in PROJECT.rglob("*"))

    transformer(tmp_path).build()

    assert sorted(p.relative_to(PROJECT) for p in PROJECT.rglob("*")) == before
    assert (tmp_path / "work" / "target" / "manifest.json").is_file()
    assert any((tmp_path / "work" / "logs").iterdir())
