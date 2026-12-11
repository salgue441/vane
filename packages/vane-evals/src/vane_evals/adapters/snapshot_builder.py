"""Builds the frozen snapshot from a Jolpica CSV dump, without the running stack.

Each step is the production one: the replayer's backfill maps the dump, the
consumer's encoder writes Bronze, the runner builds it with dbt (every test
included) and publishes. Timestamps are fixed, so the same dump always gives
the same data. Only Jolpica data goes in; nothing here reads telemetry.
"""

import hashlib
import os
import tempfile
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import fields
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from itertools import batched
from pathlib import Path
from uuid import UUID

from vane_config.domain.store import SettingsStore
from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.adapters.s3_sink import bronze_key
from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.envelope import Op
from vane_contracts.catalog import default_registry
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.system_time import SystemClock
from vane_replayer.app.backfill import Backfill
from vane_replayer.domain.events import Scalar
from vane_replayer.domain.rows import Row
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.source import SourceTable
from vane_replayer.domain.tables import Table
from vane_runner.adapters.dbt_runner import DbtRunnerInvoker
from vane_runner.adapters.dbt_transformer import DbtConfig, DbtTransformer
from vane_runner.adapters.duckdb_publisher import DuckDbPublisher
from vane_snapshots import SnapshotRef, snapshot_ref

_DIGEST_NAME = "dump.sha256"
_FROZEN_AT = datetime(2026, 1, 1, tzinfo=UTC)
_EVERY_SEASON = 9999
_ROWS_PER_FILE = 100_000
_GOLD = "gold"
_S3_ENDPOINT = "VANE_S3_ENDPOINT"


class SnapshotBuildError(Exception):
    """No snapshot could be built from the dump."""


def dump_digest(dump_dir: Path) -> str:
    """Digest the dump files the snapshot is built from.

    Raises:
        SnapshotBuildError: A file is missing.

    """
    digest = hashlib.sha256()
    for table in sorted(SourceTable, key=lambda t: t.value):
        path = dump_dir / f"formula_one_{table.value}.csv"
        try:
            content = path.read_bytes()
        except OSError as error:
            raise SnapshotBuildError(f"not a Jolpica dump: cannot read {path}") from error
        digest.update(f"{path.name} {hashlib.sha256(content).hexdigest()}\n".encode())
    return digest.hexdigest()


def snapshot_digest(snapshot_dir: Path) -> str:
    """Return the digest of the dump ``snapshot_dir`` was built from."""
    return (snapshot_dir / _DIGEST_NAME).read_text(encoding="utf-8").strip()


def build_snapshot(dump_dir: Path, out_dir: Path, warehouse_dir: Path) -> SnapshotRef:
    """Build and publish a snapshot of ``dump_dir`` into ``out_dir``.

    An earlier snapshot of the same dump is replaced.

    Raises:
        SnapshotBuildError: The dump cannot be read, or ``dbt build`` failed.

    """
    digest = dump_digest(dump_dir)
    run_id = f"{_FROZEN_AT:%Y%m%dT%H%M%S%fZ}-{digest[:6]}"
    with tempfile.TemporaryDirectory(prefix="vane-eval-build-") as scratch:
        work = Path(scratch)
        _write_bronze(dump_dir, work / "bronze")
        config = DbtConfig(
            project_dir=warehouse_dir,
            profiles_dir=warehouse_dir,
            work_dir=work / "dbt",
            gold_schema=_GOLD,
            variables={"bronze_root": str(work / "bronze")},
        )
        with _local_target():
            result = DbtTransformer(config, DbtRunnerInvoker()).build()
        if not result.success:
            raise SnapshotBuildError(f"dbt build failed: {result.error}")
        ref = snapshot_ref(out_dir, run_id)
        ref.database_path.unlink(missing_ok=True)
        publisher = DuckDbPublisher(
            out_dir, config.work_db, config.target_dir / "manifest.json", _GOLD
        )
        publisher.publish(run_id)
    (out_dir / _DIGEST_NAME).write_text(digest + "\n", encoding="utf-8")
    return ref


@contextmanager
def _local_target() -> Iterator[None]:
    """Keep the dbt profile on its local target whatever ``.env`` set."""
    endpoint = os.environ.pop(_S3_ENDPOINT, None)
    try:
        yield
    finally:
        if endpoint is not None:
            os.environ[_S3_ENDPOINT] = endpoint


class _FrozenSource:
    def read(self) -> Mapping[str, object]:
        return {"live_season": _EVERY_SEASON}


class _CollectingStore:
    """Keeps what the backfill writes; it never updates or alters a table."""

    def __init__(self) -> None:
        self.rows: dict[Table, list[Row]] = defaultdict(list)

    def upsert(self, table: Table, rows: Sequence[Row]) -> None:
        self.rows[table].extend(rows)

    def update(self, table: Table, row_id: UUID, changes: Mapping[str, Scalar]) -> None:
        raise NotImplementedError  # pragma: no cover - a backfill only inserts

    def set_drift(self, target: Table | None) -> None:
        raise NotImplementedError  # pragma: no cover - a backfill only inserts

    def transaction(self) -> AbstractContextManager[object]:
        return nullcontext()  # pragma: no cover - a backfill needs none


def _write_bronze(dump_dir: Path, root: Path) -> None:
    store = _CollectingStore()
    settings = SettingsStore(ReplayerSettings, _FrozenSource())
    Backfill(CsvDumpReader(dump_dir), store, settings, SystemClock()).run()
    encoder = ParquetEncoder.from_registry(default_registry())
    offset = 0
    for table in Table:
        for chunk in batched(store.rows[table], _ROWS_PER_FILE, strict=False):
            rows = tuple(_bronze_row(offset + i, row) for i, row in enumerate(chunk))
            offset += len(chunk)
            batch = BronzeBatch(table.value, f"vane.f1.{table.value}", 0, _FROZEN_AT, rows)
            path = root / bronze_key(batch)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(encoder.encode(batch))


def _bronze_row(offset: int, row: Row) -> BronzeRow:
    values = {field.name: _stored(getattr(row, field.name)) for field in fields(row)}
    values["created_at"] = values["updated_at"] = _FROZEN_AT
    return BronzeRow(
        offset=offset,
        op=Op("c"),
        lsn=offset + 1,
        source_ts_ms=int(_FROZEN_AT.timestamp() * 1000),
        contract_version=1,
        ingested_at=_FROZEN_AT,
        values=values,
    )


def _stored(value: object) -> object:
    """Return a value as Postgres would store it: enums as text, decimals to two places."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return value
