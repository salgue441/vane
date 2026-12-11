"""Builds the Gold models with dbt into a working DuckDB file."""

import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

import duckdb

from vane_runner.domain.build import BuildResult
from vane_runner.domain.gold import GoldModel, gold_models
from vane_runner.ports.dbt import DbtInvoker

WORK_DB_ENV = "VANE_WORK_DB"
"""Environment variable through which the dbt profile receives the working database path."""


@dataclass(frozen=True, slots=True)
class DbtConfig:
    """How to run dbt.

    Attributes:
        project_dir: The dbt project (``--project-dir``).
        profiles_dir: Directory of ``profiles.yml`` (``--profiles-dir``).
        work_dir: Scratch directory for the working database, dbt's target
            and its logs.
        gold_schema: Schema whose models are published.
        variables: Passed to dbt as ``--vars``.

    """

    project_dir: Path
    profiles_dir: Path
    work_dir: Path
    gold_schema: str
    variables: Mapping[str, str | int | float | bool]

    @property
    def work_db(self) -> Path:
        """The working database each cycle builds into."""
        return self.work_dir / "work.duckdb"

    @property
    def target_dir(self) -> Path:
        """Where dbt writes ``manifest.json`` and run results."""
        return self.work_dir / "target"

    @property
    def log_dir(self) -> Path:
        """Where dbt writes its log."""
        return self.work_dir / "logs"


class DbtTransformer:
    """Runs ``dbt build`` into a fresh working database and counts Gold rows."""

    def __init__(self, config: DbtConfig, invoker: DbtInvoker) -> None:
        """Create the transformer from its configuration and a dbt invoker."""
        self._config = config
        self._invoker = invoker

    def build(self) -> BuildResult:
        """Run the build and, if it passed, count the rows of every Gold model."""
        self._config.work_dir.mkdir(parents=True, exist_ok=True)
        self._remove_stale_database()
        with _environment({WORK_DB_ENV: str(self._config.work_db)}):
            outcome = self._invoker.invoke(self._arguments())
        if not outcome.success:
            return BuildResult(success=False, error=outcome.error or "dbt build failed")
        return self._count_rows()

    def _arguments(self) -> list[str]:
        config = self._config
        return [
            "build",
            "--project-dir",
            str(config.project_dir),
            "--profiles-dir",
            str(config.profiles_dir),
            "--target-path",
            str(config.target_dir),
            "--log-path",
            str(config.log_dir),
            "--vars",
            json.dumps(dict(config.variables)),
        ]

    def _remove_stale_database(self) -> None:
        for path in (self._config.work_db, Path(f"{self._config.work_db}.wal")):
            with suppress(FileNotFoundError):
                path.unlink()

    def _count_rows(self) -> BuildResult:
        try:
            models = self._models()
            return BuildResult(success=True, row_counts=self._row_counts(models))
        except (OSError, ValueError, duckdb.Error) as error:
            return BuildResult(success=False, error=f"cannot count Gold rows: {error}")

    def _models(self) -> list[GoldModel]:
        manifest = self._config.target_dir / "manifest.json"
        return gold_models(
            json.loads(manifest.read_text(encoding="utf-8")), self._config.gold_schema
        )

    def _row_counts(self, models: list[GoldModel]) -> dict[str, int]:
        with duckdb.connect(str(self._config.work_db), read_only=True) as connection:
            return {model.name: self._count(connection, model) for model in models}

    def _count(self, connection: duckdb.DuckDBPyConnection, model: GoldModel) -> int:
        schema = self._config.gold_schema
        query = f'SELECT count(*) FROM "{schema}"."{model.name}"'  # noqa: S608 - identifiers are validated
        row = connection.execute(query).fetchone()
        return int(row[0]) if row else 0


@contextmanager
def _environment(values: Mapping[str, str]) -> Iterator[None]:
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
