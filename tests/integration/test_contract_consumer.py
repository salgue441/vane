"""The contract consumer against the real stack: Debezium -> Redpanda -> consumer -> Bronze."""

import io
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

import boto3
import duckdb
import psycopg
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from botocore.config import Config
from confluent_kafka import Consumer, Producer
from confluent_kafka import TopicPartition as KafkaTopicPartition

from tests.integration.conftest import Message, Stack
from vane_consumer.adapters.arrow_schema import bronze_schema
from vane_consumer.main import ServiceEnvironment, read_environment, serve
from vane_contracts.catalog import default_registry

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

pytestmark = pytest.mark.integration

Pg = psycopg.Connection[tuple[Any, ...]]
Collect = Callable[..., list[Message]]
KEY = re.compile(
    r"^(?P<table>[a-z_]+)/dt=\d{4}-\d{2}-\d{2}/(?P<first>\d+)-(?P<last>\d+)-p(?P<p>\d+)\.parquet$"
)
BASE = 0x5000
# seasons, circuits (c, then c, u, d), teams, drivers, rounds, sessions, session_entries (c, u)
EVENTS_EXPECTED = 11
TABLES = ["seasons", "circuits", "teams", "drivers", "rounds", "sessions", "session_entries"]
DEADLINE_SECONDS = 90
# Not a table topic, so the shared JSON-parsing fixtures of other tests never meet the garbage.
GARBAGE_TOPIC = "vane.f1.cc_probe"


def _id(n: int) -> str:
    return str(uuid.UUID(int=BASE + n))


MINE = {_id(n) for n in range(1, 9)}


def _insert_rows(pg: Pg) -> None:
    """Insert, update and delete synthetic rows across seven tables."""
    stamp = "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'"
    base = "id, source_ref, created_at, updated_at"

    def insert(table: str, n: int, columns: str, values: str) -> None:
        pg.execute(
            f"insert into f1.{table} ({base}, {columns}) values ('{_id(n)}', 'cc-{table}-{n}',"
            f" {stamp}, {values})"
        )

    insert("seasons", 1, "year", "2032")
    insert("circuits", 2, "reference, name", "'cc_ring', 'Consumer Ring'")
    insert("teams", 3, "reference, name", "'cc_team', 'Consumer Team'")
    insert(
        "drivers",
        4,
        "reference, forename, surname, date_of_birth, permanent_number",
        "'cc_ada', 'Ada', 'Consumer', '1985-03-14', 7",
    )
    insert(
        "rounds",
        5,
        "season_id, circuit_id, number, name, race_date, is_cancelled",
        f"'{_id(1)}', '{_id(2)}', 1, 'Consumer Grand Prix', '2032-03-16', false",
    )
    insert(
        "sessions",
        6,
        "round_id, type, number, status",
        f"'{_id(5)}', 'R', 1, 'scheduled'",
    )
    insert(
        "session_entries",
        7,
        "session_id, driver_id, team_id, points, is_final",
        f"'{_id(6)}', '{_id(4)}', '{_id(3)}', 12.50, false",
    )
    pg.execute("update f1.session_entries set points = 25.00 where id = %s", (_id(7),))
    insert("circuits", 8, "reference, name", "'cc_ring_two', 'Consumer Ring Two'")
    pg.execute("update f1.circuits set name = 'Consumer Ring GP' where id = %s", (_id(8),))
    pg.execute("delete from f1.circuits where id = %s", (_id(8),))


def _s3(stack: Stack) -> "S3Client":
    return boto3.client(
        "s3",
        endpoint_url=stack.s3_endpoint,
        aws_access_key_id=stack.env["VANE_S3_ACCESS_KEY"],
        aws_secret_access_key=stack.env["VANE_S3_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )


def _keys(s3: "S3Client", bucket: str) -> set[str]:
    keys: set[str] = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        keys.update(obj["Key"] for obj in page.get("Contents", []))
    return keys


def _read(s3: "S3Client", bucket: str, key: str) -> pa.Table:
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    return pq.read_table(io.BytesIO(body))


def _offsets(stack: Stack, group: str) -> dict[tuple[str, int], tuple[int, int]]:
    """Return (committed, log end) for every non-empty partition of the CDC topics."""
    consumer = Consumer(
        {
            "bootstrap.servers": stack.kafka_bootstrap,
            "group.id": group,
            "enable.auto.commit": False,
        }
    )
    try:
        topics = consumer.list_topics(timeout=10).topics
        wanted = [
            KafkaTopicPartition(name, p)
            for name, meta in topics.items()
            if name.startswith("vane.f1.")
            for p in meta.partitions
        ]
        committed = {(t.topic, t.partition): t.offset for t in consumer.committed(wanted, 10)}
        result: dict[tuple[str, int], tuple[int, int]] = {}
        for tp in wanted:
            low, high = consumer.get_watermark_offsets(tp, timeout=10)
            if high > low:
                result[(tp.topic, tp.partition)] = (committed[(tp.topic, tp.partition)], high)
        return result
    finally:
        consumer.close()


def _drained(stack: Stack, group: str) -> bool:
    offsets = _offsets(stack, group)
    return bool(offsets) and all(done == end for done, end in offsets.values())


def _run_until(env: ServiceEnvironment, config_dir: Path, finished: Callable[[], bool]) -> int:
    stop = threading.Event()

    def watch() -> None:
        deadline = time.monotonic() + DEADLINE_SECONDS
        while time.monotonic() < deadline and not finished():
            time.sleep(0.5)
        stop.set()

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    code = serve(env, config_dir, stop)
    watcher.join(timeout=5)
    return code


@pytest.fixture(scope="module")
def landed(
    stack: Stack, pg: Pg, collect: Collect, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[str, Any]]:
    """Produce events and garbage, run the consumer until drained, and return what it did.

    The consumer writes to a bucket of its own, so the objects it lands never
    leak into tests that expect the shared bucket to hold only their files.
    """
    s3 = _s3(stack)
    bucket = f"cc-{uuid.uuid4().hex[:12]}"
    s3.create_bucket(Bucket=bucket)
    env = read_environment({**stack.env, "VANE_S3_BUCKET": bucket})
    _insert_rows(pg)
    marker = f"garbage-{uuid.uuid4().hex}"
    producer = Producer({"bootstrap.servers": stack.kafka_bootstrap})
    producer.produce(GARBAGE_TOPIC, key=b"{}", value=marker.encode())
    assert producer.flush(30) == 0
    collect(
        [f"vane.f1.{t}" for t in TABLES],
        lambda got: sum(1 for m in got if m.key.get("id") in MINE) >= EVENTS_EXPECTED,
    )

    group = f"it-consumer-{uuid.uuid4().hex[:8]}"
    config_dir = tmp_path_factory.mktemp("consumer-config")
    (config_dir / "contract-consumer.yaml").write_text(
        f"group_id: {group}\nmax_seconds: 0.5\npoll_timeout_seconds: 0.2\n"
    )
    code = _run_until(env, config_dir, lambda: _drained(stack, group))
    keys = _keys(s3, bucket)
    try:
        yield {
            "marker": marker,
            "group": group,
            "config_dir": config_dir,
            "code": code,
            "keys": keys,
            "s3": s3,
            "bucket": bucket,
            "env": env,
        }
    finally:
        for key in _keys(s3, bucket):
            s3.delete_object(Bucket=bucket, Key=key)
        s3.delete_bucket(Bucket=bucket)


def _rows(landed: dict[str, Any], table: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key in sorted(landed["keys"]):
        match = KEY.match(key)
        if match and match["table"] == table:
            rows.extend(_read(landed["s3"], landed["bucket"], key).to_pylist())
    return [r for r in rows if r["id"] in MINE]


def test_the_service_stopped_cleanly(landed: dict[str, Any]) -> None:
    assert landed["code"] == 0


def test_objects_follow_the_key_layout_and_carry_the_stream_schema(
    landed: dict[str, Any],
) -> None:
    registry = default_registry()
    bronze = [k for k in landed["keys"] if not k.startswith("dlq/") and KEY.match(k)]
    tables = {KEY.match(k)["table"] for k in bronze}  # type: ignore[index]  # filtered by KEY above
    assert {"circuits", "drivers", "session_entries", "rounds", "sessions"} <= tables
    for key in bronze:
        match = KEY.match(key)
        assert match is not None
        table = _read(landed["s3"], landed["bucket"], key)
        expected = bronze_schema(registry.model(match["table"]))
        assert [(f.name, f.type) for f in table.schema] == [(f.name, f.type) for f in expected]
        assert table["_op"].null_count == 0
        assert int(match["first"]) <= int(match["last"])


def test_circuit_changes_land_with_the_delete_before_image(landed: dict[str, Any]) -> None:
    rows = sorted(
        (r for r in _rows(landed, "circuits") if r["id"] == _id(8)), key=lambda r: r["_lsn"]
    )
    assert [r["_op"] for r in rows] == ["c", "u", "d"]
    assert [r["name"] for r in rows] == [
        "Consumer Ring Two",
        "Consumer Ring GP",
        "Consumer Ring GP",
    ]
    assert all(r["_contract_version"] == 1 for r in rows)
    assert all(isinstance(r["_ingested_at"], datetime) for r in rows)
    assert rows[0]["created_at"] == datetime(2026, 1, 1, tzinfo=UTC)


def test_dates_land_as_dates(landed: dict[str, Any]) -> None:
    (driver,) = _rows(landed, "drivers")
    assert driver["date_of_birth"] == date(1985, 3, 14)
    (race,) = _rows(landed, "rounds")
    assert race["race_date"] == date(2032, 3, 16)


def test_points_land_as_exact_decimals(landed: dict[str, Any]) -> None:
    rows = sorted(_rows(landed, "session_entries"), key=lambda r: r["_lsn"])
    assert [r["points"] for r in rows] == [Decimal("12.50"), Decimal("25.00")]
    assert [r["_op"] for r in rows] == ["c", "u"]


def test_garbage_is_quarantined_in_the_topic_and_in_bronze(
    landed: dict[str, Any], collect: Collect
) -> None:
    marker = landed["marker"]
    dead = collect(
        ["vane.dlq"],
        lambda got: any(marker in (m.value or {}).get("payload", "") for m in got),
    )
    (record,) = [m.value for m in dead if m.value and marker in m.value["payload"]]
    assert record["reason"] == "not_json"
    assert (record["topic"], record["stream"]) == (GARBAGE_TOPIC, "cc_probe")
    assert record["contract_version"] is None
    stored = [k for k in landed["keys"] if k.startswith("dlq/dt=")]
    payloads = [
        p for k in stored for p in _read(landed["s3"], landed["bucket"], k)["payload"].to_pylist()
    ]
    assert marker in payloads


def test_bronze_is_readable_by_duckdb_with_hive_partitions(
    stack: Stack, landed: dict[str, Any]
) -> None:
    con = duckdb.connect()
    con.execute("install httpfs")
    con.execute("load httpfs")
    con.execute(
        "create secret (type s3, key_id ?, secret ?, endpoint ?, url_style 'path',"
        " use_ssl false, region 'us-east-1')",
        [
            stack.env["VANE_S3_ACCESS_KEY"],
            stack.env["VANE_S3_SECRET_KEY"],
            stack.s3_endpoint.removeprefix("http://"),
        ],
    )
    count = con.execute(
        f"select count(*) from read_parquet('s3://{landed['bucket']}/circuits/*/*.parquet',"
        " hive_partitioning=true) where name like 'Consumer Ring%'"
    ).fetchone()
    assert count == (4,)


def test_committed_offsets_equal_the_log_end(stack: Stack, landed: dict[str, Any]) -> None:
    offsets = _offsets(stack, landed["group"])
    assert offsets
    assert all(done == end for done, end in offsets.values()), offsets


def test_a_second_instance_in_the_same_group_writes_nothing_new(
    landed: dict[str, Any], collect: Collect
) -> None:
    before = _keys(landed["s3"], landed["bucket"])
    deadline = time.monotonic() + 4
    code = _run_until(landed["env"], landed["config_dir"], lambda: time.monotonic() > deadline)
    assert code == 0
    assert _keys(landed["s3"], landed["bucket"]) == before
    dlq = collect(["vane.dlq"], bool, settle=1.0)
    assert sum(1 for m in dlq if landed["marker"] in (m.value or {}).get("payload", "")) == 1
