"""A small hand-built Gold snapshot for tests, shaped like the planned marts.

``build_gold_snapshot`` publishes it exactly as the runner publishes a real
one: ``gold-<run_id>.duckdb`` with one table per model in schema ``main``, the
dbt-shaped ``manifest-<run_id>.json`` and the ``CURRENT`` pointer. Nothing is
committed as a binary; the files are built when a test asks for them.
"""

import json
import os
import signal
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from vane_models.domain.classification import Classification
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder
from vane_snapshots import SnapshotRef, snapshot_ref

GOLD_RUN_ID = "20261211T100000000000Z-aaaaaa"

type Row = tuple[object, ...]


@dataclass(frozen=True, slots=True)
class _Column:
    name: str
    sql_type: str
    description: str


@dataclass(frozen=True, slots=True)
class _Model:
    name: str
    description: str
    grain: str
    joins: tuple[str, ...]
    columns: tuple[_Column, ...]
    rows: tuple[Row, ...]


_DRIVERS = _Model(
    "dim_drivers",
    "One row per driver who has taken part in a race, with the name they race under.",
    "one row per driver",
    (),
    (
        _Column("id", "VARCHAR", "Driver identifier."),
        _Column("code", "VARCHAR", "Three-letter timing abbreviation."),
        _Column("forename", "VARCHAR", "Given name."),
        _Column("surname", "VARCHAR", "Family name."),
        _Column("nationality", "VARCHAR", "Nationality as a demonym."),
    ),
    (
        ("d1", "HAM", "Lewis", "Hamilton", "British"),
        ("d2", "VER", "Max", "Verstappen", "Dutch"),
        ("d3", "LEC", "Charles", "Leclerc", "Monegasque"),
        ("d4", "NOR", "Lando", "Norris", "British"),
        ("d5", "ALO", "Fernando", "Alonso", "Spanish"),
        ("d6", "PER", "Sergio", "Perez", "Mexican"),
    ),
)

_RACES = _Model(
    "dim_races",
    "One row per Grand Prix weekend with its circuit and date.",
    "one row per race",
    (),
    (
        _Column("id", "VARCHAR", "Race identifier."),
        _Column("season", "INTEGER", "Championship year."),
        _Column("round", "INTEGER", "Round number within the season."),
        _Column("name", "VARCHAR", "Official name of the Grand Prix."),
        _Column("circuit_name", "VARCHAR", "Name of the circuit."),
        _Column("race_date", "DATE", "Date the race was run."),
    ),
    (
        ("r1", 2024, 1, "Bahrain Grand Prix", "Bahrain International Circuit", "2024-03-02"),
        ("r2", 2024, 2, "Saudi Arabian Grand Prix", "Jeddah Corniche Circuit", "2024-03-09"),
        ("r3", 2024, 3, "Australian Grand Prix", "Albert Park Circuit", "2024-03-24"),
        ("r4", 2023, 1, "Bahrain Grand Prix", "Bahrain International Circuit", "2023-03-05"),
    ),
)

_RESULTS = _Model(
    "mart_race_results",
    "Final classification of every driver in every race and sprint, with points scored.",
    "one row per driver per race session",
    (
        "mart_race_results.driver_id = dim_drivers.id",
        "mart_race_results.race_id = dim_races.id",
    ),
    (
        _Column("race_id", "VARCHAR", "Race the result belongs to."),
        _Column("driver_id", "VARCHAR", "Driver who finished."),
        _Column("grid", "INTEGER", "Starting position; 0 for the pit lane."),
        _Column("position", "INTEGER", "Finishing position; null when not classified."),
        _Column("points", "DECIMAL(5,2)", "Championship points scored."),
        _Column("status", "VARCHAR", "Why the driver finished, e.g. finished or retired."),
    ),
    tuple(
        (
            race,
            driver,
            index + 1,
            None if (race, driver) == ("r3", "d6") else index + 1,
            (25, 18, 15, 12, 10, 8)[index],
            "retired" if (race, driver) == ("r3", "d6") else "finished",
        )
        for race in ("r1", "r2", "r3")
        for index, driver in enumerate(("d2", "d1", "d3", "d4", "d5", "d6"))
    ),
)

_STANDINGS = _Model(
    "mart_driver_standings",
    "Cumulative drivers' championship standing after each round.",
    "one row per driver per round",
    ("mart_driver_standings.driver_id = dim_drivers.id",),
    (
        _Column("driver_id", "VARCHAR", "Driver the standing is for."),
        _Column("season", "INTEGER", "Championship year."),
        _Column("round", "INTEGER", "Round after which the standing holds."),
        _Column("points", "DECIMAL(6,2)", "Cumulative points."),
        _Column("position", "INTEGER", "Championship position."),
    ),
    tuple(
        (driver, 2024, round_, points * round_, index + 1)
        for round_ in (1, 2, 3)
        for index, (driver, points) in enumerate(
            (("d2", 25), ("d1", 18), ("d3", 15), ("d4", 12), ("d5", 10), ("d6", 8))
        )
    ),
)

_LAPS = _Model(
    "mart_lap_pace",
    "Clean laps only: not the first lap, not a pit in or out lap. Lap times in milliseconds.",
    "one row per clean lap per driver",
    (
        "mart_lap_pace.driver_id = dim_drivers.id",
        "mart_lap_pace.race_id = dim_races.id",
    ),
    (
        _Column("race_id", "VARCHAR", "Race the lap was driven in."),
        _Column("driver_id", "VARCHAR", "Driver who drove the lap."),
        _Column("lap_number", "INTEGER", "Lap number, starting at 1."),
        _Column("lap_time_ms", "INTEGER", "Lap duration in milliseconds."),
    ),
    tuple(
        ("r1", driver, lap, 92_000 + index * 150 + lap * 12)
        for index, driver in enumerate(("d2", "d1", "d3", "d4"))
        for lap in range(2, 12)
    ),
)

_MODELS = (_DRIVERS, _RACES, _RESULTS, _STANDINGS, _LAPS)
GOLD_TABLES: tuple[str, ...] = tuple(model.name for model in _MODELS)


def gold_manifest() -> dict[str, Any]:
    """Return a manifest shaped like dbt's: models plus a node that is not a model.

    Column ``data_type`` is ``None``, as dbt writes it when no contract is
    enforced; real types come from the snapshot database.
    """
    nodes: dict[str, Any] = {f"model.vane.{model.name}": _node(model) for model in _MODELS}
    nodes["test.vane.not_null_dim_drivers_id"] = {
        "resource_type": "test",
        "name": "not_null_dim_drivers_id",
        "schema": "gold_dbt_test__audit",
    }
    nodes["model.vane.stg_drivers"] = {
        "resource_type": "model",
        "name": "stg_drivers",
        "alias": "stg_drivers",
        "schema": "silver",
        "description": "Staging view; never published.",
        "meta": {},
        "columns": {},
        "config": {"materialized": "view"},
    }
    return {"metadata": {"dbt_schema_version": "fixture"}, "nodes": nodes}


def build_gold_snapshot(directory: Path, run_id: str = GOLD_RUN_ID) -> SnapshotRef:
    """Publish the fixture snapshot into ``directory`` and point ``CURRENT`` at it.

    Args:
        directory: The snapshot directory; created when missing.
        run_id: Run identifier of the snapshot.

    Returns:
        The published snapshot.

    """
    directory.mkdir(parents=True, exist_ok=True)
    ref = snapshot_ref(directory, run_id)
    connection = duckdb.connect(str(ref.database_path))
    try:
        for model in _MODELS:
            _create(connection, model)
    finally:
        connection.close()
    ref.manifest_path.write_text(json.dumps(gold_manifest(), indent=2), encoding="utf-8")
    (directory / "CURRENT").write_text(run_id, encoding="utf-8")
    return ref


def _node(model: _Model) -> dict[str, Any]:
    return {
        "resource_type": "model",
        "name": model.name,
        "alias": model.name,
        "schema": "gold",
        "description": model.description,
        "meta": {"grain": model.grain, "joins": list(model.joins)},
        "config": {"materialized": "table"},
        "columns": {
            column.name: {
                "name": column.name,
                "description": column.description,
                "data_type": None,
            }
            for column in model.columns
        },
    }


def _create(connection: duckdb.DuckDBPyConnection, model: _Model) -> None:
    definition = ", ".join(f"{column.name} {column.sql_type}" for column in model.columns)
    connection.execute(f"CREATE TABLE main.{model.name} ({definition})")
    marks = ", ".join("?" for _ in model.columns)
    connection.executemany(f"INSERT INTO main.{model.name} VALUES ({marks})", list(model.rows))  # noqa: S608 - fixed names


class StubClassifier:
    """A ``TextClassifier`` that says what a test tells it to."""

    def __init__(self, default: str, labels: tuple[str, ...]) -> None:
        """Answer ``default`` with certainty unless told otherwise."""
        self._default = default
        self._labels = labels
        self._answers: dict[str, tuple[str, float]] = {}
        self.seen: list[str] = []

    @property
    def labels(self) -> tuple[str, ...]:
        """Every label."""
        return self._labels

    def answer(self, text: str, label: str, confidence: float) -> None:
        """Classify ``text`` as ``label`` from now on."""
        self._answers[text] = (label, confidence)

    def classify(self, text: str) -> Classification:
        """Return the prepared label of ``text``."""
        self.seen.append(text)
        label, confidence = self._answers.get(text, (self._default, 1.0))
        return Classification(label, confidence, {label: confidence})


@dataclass(frozen=True, slots=True)
class StubClassifiers:
    """The agent's two classifiers, both stubs."""

    injection_stub: TextClassifier
    answerability_stub: TextClassifier

    def injection(self, embedder: Embedder) -> TextClassifier:  # noqa: ARG002 - port signature
        """Return the injection stub."""
        return self.injection_stub

    def answerability(self, embedder: Embedder) -> TextClassifier:  # noqa: ARG002 - port signature
        """Return the answerability stub."""
        return self.answerability_stub


def write_health(directory: Path, *, finished_at: datetime, failed: bool = False) -> None:
    """Write a ``health.json`` whose last publish finished at ``finished_at``."""
    stamp = finished_at.strftime("%Y-%m-%dT%H:%M:%SZ")
    document = {
        "last_attempt": {
            "run_id": GOLD_RUN_ID,
            "status": "failed" if failed else "success",
            "finished_at": stamp,
            "error": "build failed" if failed else None,
        },
        "last_success": {"run_id": GOLD_RUN_ID, "finished_at": stamp},
        "row_counts": {model.name: len(model.rows) for model in _MODELS},
        "dlq_counts": {},
    }
    (directory / "health.json").write_text(json.dumps(document), encoding="utf-8")


def stuck_worker(connection: object, job: object) -> None:  # noqa: ARG001 - a worker's signature
    """Never answer: a query worker for testing the wall-clock kill."""
    time.sleep(3600)


def crashing_worker(connection: object, job: object) -> None:  # noqa: ARG001 - a worker's signature
    """Die by a signal, as the kernel kills a query worker out of memory."""
    os.kill(os.getpid(), signal.SIGKILL)


def silent_worker(connection: object, job: object) -> None:
    """Exit without sending a reply: a query worker that fails silently."""


def read_sql_corpus(path: Path) -> list[str]:
    """Read statements from a corpus file.

    Statements are separated by a line holding only ``---``; blank statements
    and statements that start with ``#`` are skipped, so cases can be added,
    commented out and explained in the file itself.

    Args:
        path: The corpus file.

    Returns:
        The statements, whitespace around each stripped.

    """
    blocks = path.read_text(encoding="utf-8").split("\n---\n")
    return [
        block.strip() for block in blocks if block.strip() and not block.lstrip().startswith("#")
    ]
