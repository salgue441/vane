"""Dead letter sinks: the ``vane.dlq`` topic and ``dlq/`` objects in Bronze."""

import io
import json
from collections.abc import Callable
from datetime import UTC
from typing import Any, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from vane_consumer.adapters.s3_sink import ObjectPutter
from vane_consumer.domain.dlq import DeadLetterBatch, DlqRecord
from vane_consumer.ports.sinks import DeadLetterSink

_FLUSH_TIMEOUT_SECONDS = 30.0

DLQ_SCHEMA = pa.schema(
    (
        pa.field("stream", pa.string(), nullable=False),
        pa.field("contract_version", pa.int32(), nullable=True),
        pa.field("reason", pa.string(), nullable=False),
        pa.field("detail", pa.string(), nullable=False),
        pa.field("payload", pa.string(), nullable=False),
        pa.field("topic", pa.string(), nullable=False),
        pa.field("partition", pa.int32(), nullable=False),
        pa.field("offset", pa.int64(), nullable=False),
        pa.field("quarantined_at", pa.timestamp("us", tz="UTC"), nullable=False),
    )
)


def dlq_payload(record: DlqRecord) -> dict[str, Any]:
    """Return the JSON-ready form of a dead letter record."""
    return {
        "stream": record.stream,
        "contract_version": record.contract_version,
        "reason": record.reason,
        "detail": record.detail,
        "payload": record.payload,
        "topic": record.topic,
        "partition": record.partition,
        "offset": record.offset,
        "quarantined_at": record.quarantined_at.isoformat(),
    }


def dlq_key(batch: DeadLetterBatch) -> str:
    """Return the object key of a batch: ``dlq/dt=<date>/<topic>-p<partition>-<first>-<last>``."""
    day = batch.created_at.astimezone(UTC).date().isoformat()
    name = f"{batch.topic}-p{batch.partition}-{batch.first_offset}-{batch.last_offset}"
    return f"dlq/dt={day}/{name}.parquet"


class MessageProducer(Protocol):
    """The part of a Kafka producer the dead letter sink uses."""

    def produce(
        self, topic: str, *, key: bytes, value: bytes, on_delivery: Callable[[Any, Any], None]
    ) -> None:
        """Queue a message; ``on_delivery(error, message)`` reports the outcome."""
        ...

    def flush(self, timeout: float) -> int:
        """Wait for queued messages and return how many are still undelivered."""
        ...


class KafkaDeadLetterSink:
    """Publishes each quarantined message to the dead letter topic as JSON."""

    def __init__(self, producer: MessageProducer, topic: str) -> None:
        """Create a sink publishing to ``topic``."""
        self._producer = producer
        self._topic = topic

    def send(self, batch: DeadLetterBatch) -> None:
        """Publish every record and wait for the broker to acknowledge them.

        Raises:
            RuntimeError: A record was rejected by the broker.
            TimeoutError: Records were still undelivered after the wait.

        """
        errors: list[object] = []

        def on_delivery(error: object, _message: object) -> None:
            if error is not None:
                errors.append(error)

        for record in batch.records:
            origin = {"topic": record.topic, "partition": record.partition, "offset": record.offset}
            key = json.dumps(origin).encode()
            value = json.dumps(dlq_payload(record)).encode()
            self._producer.produce(self._topic, key=key, value=value, on_delivery=on_delivery)
        remaining = self._producer.flush(_FLUSH_TIMEOUT_SECONDS)
        if errors:
            msg = f"dead letter delivery rejected: {errors[0]}"
            raise RuntimeError(msg)
        if remaining:
            msg = f"{remaining} message(s) not delivered to {self._topic}"
            raise TimeoutError(msg)


class S3DeadLetterSink:
    """Stores each batch of quarantined messages as one Parquet object."""

    def __init__(self, client: ObjectPutter, bucket: str) -> None:
        """Create a sink writing to ``bucket`` through ``client``."""
        self._client = client
        self._bucket = bucket

    def send(self, batch: DeadLetterBatch) -> None:
        """Store the batch under its idempotent key."""
        table = pa.Table.from_pylist([dlq_payload_typed(r) for r in batch.records], DLQ_SCHEMA)
        sink = io.BytesIO()
        pq.write_table(table, sink)
        self._client.put_object(Bucket=self._bucket, Key=dlq_key(batch), Body=sink.getvalue())


def dlq_payload_typed(record: DlqRecord) -> dict[str, Any]:
    """Return the record as column values, with a real timestamp."""
    return {**dlq_payload(record), "quarantined_at": record.quarantined_at}


class CompositeDeadLetterSink:
    """Delivers to several sinks; every one must succeed."""

    def __init__(self, *sinks: DeadLetterSink) -> None:
        """Create a sink delivering to ``sinks`` in order."""
        self._sinks = sinks

    def send(self, batch: DeadLetterBatch) -> None:
        """Deliver to every sink, then raise if any of them failed.

        Raises:
            ExceptionGroup: One or more sinks failed.

        """
        failures: list[Exception] = []
        for sink in self._sinks:
            try:
                sink.send(batch)
            except Exception as error:
                failures.append(error)
        if failures:
            msg = "dead letter delivery failed"
            raise ExceptionGroup(msg, failures)
