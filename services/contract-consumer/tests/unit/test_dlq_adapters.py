import io
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from vane_consumer.adapters.dlq import (
    DLQ_SCHEMA,
    CompositeDeadLetterSink,
    KafkaDeadLetterSink,
    S3DeadLetterSink,
    dlq_key,
    dlq_payload,
)
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord

WHEN = datetime(2026, 12, 10, 23, 59, 59, 123456, tzinfo=UTC)


def record(offset: int, version: int | None = 1) -> DlqRecord:
    return DlqRecord(
        "circuits", version, "unknown_field", "surprise: extra_forbidden", '{"x": 1}',
        "vane.f1.circuits", 2, offset, WHEN,
    )  # fmt: skip


def batch(*offsets: int) -> DeadLetterBatch:
    return DeadLetterBatch("vane.f1.circuits", 2, WHEN, tuple(record(o) for o in offsets))


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bytes, bytes]] = []
        self.pending: list[Callable[[Any, Any], None]] = []
        self.error: object = None
        self.unflushed = 0

    def produce(
        self, topic: str, *, key: bytes, value: bytes, on_delivery: Callable[[Any, Any], None]
    ) -> None:
        self.sent.append((topic, key, value))
        self.pending.append(on_delivery)

    def flush(self, timeout: float) -> int:  # noqa: ARG002  (producer API)
        for callback in self.pending:
            callback(self.error, None)
        self.pending.clear()
        return self.unflushed


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.fail = False

    def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> object:  # noqa: N803  (boto3 API)
        if self.fail:
            msg = "s3 down"
            raise ConnectionError(msg)
        self.objects[(Bucket, Key)] = Body
        return {}


def test_the_payload_has_every_field_of_the_dlq_record() -> None:
    assert dlq_payload(record(7)) == {
        "stream": "circuits",
        "contract_version": 1,
        "reason": "unknown_field",
        "detail": "surprise: extra_forbidden",
        "payload": '{"x": 1}',
        "topic": "vane.f1.circuits",
        "partition": 2,
        "offset": 7,
        "quarantined_at": "2026-12-10T23:59:59.123456+00:00",
    }


def test_a_missing_contract_version_is_null() -> None:
    assert dlq_payload(record(7, version=None))["contract_version"] is None


def test_kafka_sink_produces_one_json_message_per_record() -> None:
    producer = FakeProducer()
    KafkaDeadLetterSink(producer, "vane.dlq").send(batch(4, 5))
    assert [(t, json.loads(k)) for t, k, _ in producer.sent] == [
        ("vane.dlq", {"topic": "vane.f1.circuits", "partition": 2, "offset": 4}),
        ("vane.dlq", {"topic": "vane.f1.circuits", "partition": 2, "offset": 5}),
    ]
    assert json.loads(producer.sent[0][2])["offset"] == 4


def test_kafka_sink_raises_when_a_delivery_report_carries_an_error() -> None:
    producer = FakeProducer()
    producer.error = "broker unreachable"
    with pytest.raises(RuntimeError, match="broker unreachable"):
        KafkaDeadLetterSink(producer, "vane.dlq").send(batch(4))


def test_kafka_sink_raises_when_messages_are_still_queued_after_the_flush() -> None:
    producer = FakeProducer()
    producer.unflushed = 1
    with pytest.raises(TimeoutError, match="1 message"):
        KafkaDeadLetterSink(producer, "vane.dlq").send(batch(4))


def test_the_dlq_key_names_topic_partition_and_offsets() -> None:
    assert dlq_key(batch(4, 9)) == "dlq/dt=2026-12-10/vane.f1.circuits-p2-4-9.parquet"


def test_s3_sink_stores_the_records_as_parquet_with_the_dlq_schema() -> None:
    s3 = FakeS3()
    S3DeadLetterSink(s3, "bronze").send(batch(4, 9))
    (((bucket, key), body),) = s3.objects.items()
    assert (bucket, key) == ("bronze", "dlq/dt=2026-12-10/vane.f1.circuits-p2-4-9.parquet")
    table = pq.read_table(io.BytesIO(body))
    assert table.schema.names == [
        "stream", "contract_version", "reason", "detail", "payload",
        "topic", "partition", "offset", "quarantined_at",
    ]  # fmt: skip
    assert table["offset"].to_pylist() == [4, 9]
    assert table["quarantined_at"].to_pylist() == [WHEN, WHEN]
    assert table["contract_version"].to_pylist() == [1, 1]


def test_the_dlq_schema_types() -> None:
    assert DLQ_SCHEMA.field("contract_version").type == pa.int32()
    assert DLQ_SCHEMA.field("contract_version").nullable
    assert DLQ_SCHEMA.field("partition").type == pa.int32()
    assert DLQ_SCHEMA.field("offset").type == pa.int64()
    assert DLQ_SCHEMA.field("quarantined_at").type == pa.timestamp("us", tz="UTC")


def test_s3_sink_stores_a_null_contract_version() -> None:
    s3 = FakeS3()
    undecodable = DeadLetterBatch("vane.f1.circuits", 2, WHEN, (record(1, version=None),))
    S3DeadLetterSink(s3, "bronze").send(undecodable)
    (body,) = s3.objects.values()
    assert pq.read_table(io.BytesIO(body))["contract_version"].to_pylist() == [None]


def test_s3_sink_propagates_storage_errors() -> None:
    s3 = FakeS3()
    s3.fail = True
    with pytest.raises(ConnectionError):
        S3DeadLetterSink(s3, "bronze").send(batch(1))


class Recorder:
    def __init__(self, name: str, log: list[str], fail: bool = False) -> None:
        self.name, self.log, self.fail = name, log, fail

    def send(self, batch: DeadLetterBatch) -> None:  # noqa: ARG002  (port signature)
        self.log.append(self.name)
        if self.fail:
            msg = self.name
            raise ConnectionError(msg)


def test_the_composite_sends_to_every_sink_in_order() -> None:
    log: list[str] = []
    CompositeDeadLetterSink(Recorder("kafka", log), Recorder("s3", log)).send(batch(1))
    assert log == ["kafka", "s3"]


def test_the_composite_still_tries_later_sinks_but_reports_the_failure() -> None:
    log: list[str] = []
    composite = CompositeDeadLetterSink(Recorder("kafka", log, fail=True), Recorder("s3", log))
    with pytest.raises(ExceptionGroup):
        composite.send(batch(1))
    assert log == ["kafka", "s3"]
