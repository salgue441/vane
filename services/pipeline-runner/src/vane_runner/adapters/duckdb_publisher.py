"""Publishes Gold models from a working DuckDB file as immutable snapshots."""

import contextlib
import json
import os
from pathlib import Path

import duckdb

from vane_runner.adapters.atomic import atomic_write_bytes, atomic_write_text, fsync_directory
from vane_runner.adapters.pruning import prune_snapshots
from vane_runner.domain.errors import PublishError
from vane_runner.domain.gold import GoldModel, gold_models
from vane_runner.snapshots import CURRENT_NAME, snapshot_ref

_SNAPSHOT_ALIAS = "vane_snapshot_out"


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


class DuckDbPublisher:
    """Copies the Gold models into ``gold-<run_id>.duckdb`` and moves ``CURRENT``.

    Files are made visible in dependency order: the database, then its
    manifest, then the ``CURRENT`` pointer. Each appears under its final
    name only when complete, so a reader that follows ``CURRENT`` always
    finds a complete snapshot.
    """

    def __init__(self, snapshot_dir: Path, work_db: Path, manifest: Path, gold_schema: str) -> None:
        """Configure the publisher.

        Args:
            snapshot_dir: Directory that holds snapshots and ``CURRENT``.
            work_db: The working database the build wrote.
            manifest: The dbt ``manifest.json`` of that build.
            gold_schema: Schema whose models are published.

        """
        self._snapshot_dir = snapshot_dir
        self._work_db = work_db
        self._manifest = manifest
        self._gold_schema = gold_schema

    def publish(self, run_id: str) -> Path:
        """Publish the working database as snapshot ``run_id``.

        Returns:
            Path of the published database file.

        Raises:
            PublishError: Nothing was made visible to readers.

        """
        manifest_bytes = self._read_manifest()
        models = self._models(manifest_bytes)
        ref = snapshot_ref(self._snapshot_dir, run_id)
        if ref.database_path.exists():
            raise PublishError(f"snapshot {run_id} already exists")
        staging = self._snapshot_dir / f".gold-{run_id}.staging"
        leftovers = (staging, Path(f"{staging}.wal"), ref.database_path, ref.manifest_path)
        try:
            self._snapshot_dir.mkdir(parents=True, exist_ok=True)
            self._write_database(staging, models)
            _flush(staging)
            staging.replace(ref.database_path)
            atomic_write_bytes(ref.manifest_path, manifest_bytes)
            atomic_write_text(self._snapshot_dir / CURRENT_NAME, run_id)
        except PublishError:
            _remove(*leftovers)
            raise
        except (duckdb.Error, OSError) as error:
            _remove(*leftovers)
            raise PublishError(f"publishing {run_id} failed: {error}") from error
        return ref.database_path

    def prune(self, keep: int) -> None:
        """Delete all but the newest ``keep`` snapshots, never the current one."""
        prune_snapshots(self._snapshot_dir, keep)

    def _read_manifest(self) -> bytes:
        try:
            return self._manifest.read_bytes()
        except OSError as error:
            raise PublishError(f"cannot read dbt manifest: {error}") from error

    def _models(self, manifest_bytes: bytes) -> list[GoldModel]:
        try:
            models = gold_models(json.loads(manifest_bytes), self._gold_schema)
        except ValueError as error:
            raise PublishError(f"unusable dbt manifest: {error}") from error
        if not models:
            raise PublishError(f"dbt manifest has no models in schema {self._gold_schema!r}")
        return models

    def _write_database(self, target: Path, models: list[GoldModel]) -> None:
        source = _quote(self._work_db.stem)
        connection = duckdb.connect()
        try:
            connection.execute(f"ATTACH {_literal(str(self._work_db))} AS {source} (READ_ONLY)")
            connection.execute(f"ATTACH {_literal(str(target))} AS {_SNAPSHOT_ALIAS}")
            for model in models:
                self._copy_model(connection, source, model)
            connection.execute(f"DETACH {_SNAPSHOT_ALIAS}")
        finally:
            connection.close()

    def _copy_model(
        self, connection: duckdb.DuckDBPyConnection, source: str, model: GoldModel
    ) -> None:
        schema = _quote(self._gold_schema)
        name = _quote(model.name)
        found = connection.execute(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_schema = ? AND table_name = ? AND table_catalog = ?",
            [self._gold_schema, model.name, self._work_db.stem],
        ).fetchone()
        if not found or found[0] == 0:
            raise PublishError(
                f"model {self._gold_schema}.{model.name} is not in the working database"
            )
        connection.execute(
            f"CREATE TABLE {_SNAPSHOT_ALIAS}.main.{name} AS SELECT * FROM {source}.{schema}.{name}"  # noqa: S608 - identifiers are validated and quoted
        )


def _flush(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    fsync_directory(path.parent)


def _remove(*paths: Path) -> None:
    for path in paths:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()
