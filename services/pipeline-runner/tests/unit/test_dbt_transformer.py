import json
import os
from collections.abc import Callable
from pathlib import Path

import duckdb
import pytest

from vane_runner.adapters.dbt_transformer import DbtConfig, DbtTransformer
from vane_runner.ports.dbt import DbtOutcome
from vane_runner.testing import make_work_database


class FakeInvoker:
    """Stands in for dbt: records the call and runs a scripted side effect."""

    def __init__(self, outcome: DbtOutcome, effect: Callable[[], None] = lambda: None) -> None:
        self.outcome = outcome
        self.effect = effect
        self.calls: list[list[str]] = []
        self.environment: list[str | None] = []

    def invoke(self, args: list[str]) -> DbtOutcome:
        self.calls.append(args)
        self.environment.append(os.environ.get("VANE_WORK_DB"))
        self.effect()
        return self.outcome


@pytest.fixture
def config(tmp_path: Path) -> DbtConfig:
    return DbtConfig(
        project_dir=tmp_path / "project",
        profiles_dir=tmp_path / "profiles",
        work_dir=tmp_path / "snapshots" / "work",
        gold_schema="gold",
        variables={"bronze_root": "/b", "limit": 3},
    )


def writes_work_database(
    config: DbtConfig, *, rows: int = 3, gold_view: bool = False
) -> Callable[[], None]:
    def effect() -> None:
        manifest = config.target_dir / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        make_work_database(config.work_db, manifest, rows=rows, gold_view=gold_view)

    return effect


def test_dbt_is_invoked_with_the_documented_arguments(config: DbtConfig) -> None:
    invoker = FakeInvoker(DbtOutcome(success=False, error="x"))

    DbtTransformer(config, invoker).build()

    args = invoker.calls[0]
    assert args[0] == "build"
    flags = dict(zip(args[1::2], args[2::2], strict=True))
    assert flags["--project-dir"] == str(config.project_dir)
    assert flags["--profiles-dir"] == str(config.profiles_dir)
    assert flags["--target-path"] == str(config.work_dir / "target")
    assert flags["--log-path"] == str(config.work_dir / "logs")
    assert json.loads(flags["--vars"]) == {"bronze_root": "/b", "limit": 3}


def test_the_working_database_path_is_given_through_the_environment(config: DbtConfig) -> None:
    invoker = FakeInvoker(DbtOutcome(success=False, error="x"))

    DbtTransformer(config, invoker).build()

    assert invoker.environment == [str(config.work_dir / "work.duckdb")]
    assert "VANE_WORK_DB" not in os.environ


def test_the_environment_is_restored_even_if_dbt_raises(config: DbtConfig) -> None:
    def explode() -> None:
        raise RuntimeError("boom")

    invoker = FakeInvoker(DbtOutcome(success=True), explode)

    with pytest.raises(RuntimeError, match="boom"):
        DbtTransformer(config, invoker).build()

    assert "VANE_WORK_DB" not in os.environ


def test_a_stale_working_database_is_removed_before_building(config: DbtConfig) -> None:
    config.work_dir.mkdir(parents=True)
    config.work_db.write_text("stale")
    Path(f"{config.work_db}.wal").write_text("stale")
    seen: list[bool] = []
    invoker = FakeInvoker(
        DbtOutcome(success=False, error="x"),
        lambda: seen.append(config.work_db.exists() or Path(f"{config.work_db}.wal").exists()),
    )

    DbtTransformer(config, invoker).build()

    assert seen == [False]


def test_a_failed_build_reports_dbts_error_and_no_rows(config: DbtConfig) -> None:
    invoker = FakeInvoker(DbtOutcome(success=False, error="test t failed"))

    result = DbtTransformer(config, invoker).build()

    assert (result.success, result.error, dict(result.row_counts)) == (False, "test t failed", {})


def test_a_green_build_counts_rows_of_every_gold_model(config: DbtConfig) -> None:
    invoker = FakeInvoker(DbtOutcome(success=True), writes_work_database(config, rows=5))

    result = DbtTransformer(config, invoker).build()

    assert result.success
    assert result.error is None
    assert dict(result.row_counts) == {"dim_a": 5, "mart_b": 1}


def test_gold_views_are_counted_too(config: DbtConfig) -> None:
    invoker = FakeInvoker(DbtOutcome(success=True), writes_work_database(config, gold_view=True))

    result = DbtTransformer(config, invoker).build()

    assert dict(result.row_counts)["v_c"] == 3


def test_a_missing_manifest_fails_the_build(config: DbtConfig) -> None:
    result = DbtTransformer(config, FakeInvoker(DbtOutcome(success=True))).build()

    assert not result.success
    assert result.error is not None
    assert "manifest" in result.error


def test_a_gold_model_absent_from_the_database_fails_the_build(config: DbtConfig) -> None:
    def effect() -> None:
        writes_work_database(config)()
        with duckdb.connect(str(config.work_db)) as connection:
            connection.execute("DROP TABLE gold.mart_b")

    result = DbtTransformer(config, FakeInvoker(DbtOutcome(success=True), effect)).build()

    assert not result.success
    assert result.error is not None
    assert "mart_b" in result.error


def test_a_preexisting_working_database_variable_is_restored(
    config: DbtConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VANE_WORK_DB", "/mine.duckdb")

    DbtTransformer(config, FakeInvoker(DbtOutcome(success=False, error="x"))).build()

    assert os.environ["VANE_WORK_DB"] == "/mine.duckdb"
