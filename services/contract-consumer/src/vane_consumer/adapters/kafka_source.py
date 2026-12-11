"""Event source reading CDC and telemetry topics with confluent-kafka and manual commits."""

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol

from confluent_kafka import KafkaError
from confluent_kafka import TopicPartition as KafkaTopicPartition

from vane_consumer.domain.messages import RawMessage, TopicPartition

_BENIGN = frozenset({KafkaError._PARTITION_EOF, KafkaError.UNKNOWN_TOPIC_OR_PART})
_METADATA_REFRESH_MS = 1000


def topic_regex(*prefixes: str) -> str:
    """Return a subscription pattern matching every topic under any of ``prefixes``."""
    escaped = "|".join(re.escape(prefix) for prefix in prefixes)
    return f"^({escaped}).*" if len(prefixes) > 1 else f"^{escaped}.*"


def consumer_config(bootstrap: str, group_id: str) -> dict[str, Any]:
    """Return the confluent-kafka settings of the consumer.

    Auto commit is off because commits follow durable writes. Topics are
    created by the connector on the first event, so metadata is refreshed
    every second to notice them.
    """
    return {
        "bootstrap.servers": bootstrap,
        "group.id": group_id,
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
        "topic.metadata.refresh.interval.ms": _METADATA_REFRESH_MS,
    }


class _Record(Protocol):
    def error(self) -> Any: ...  # noqa: ANN401  (librdkafka error object)
    def topic(self) -> str | None: ...
    def partition(self) -> int | None: ...
    def offset(self) -> int | None: ...
    def key(self) -> bytes | None: ...
    def value(self) -> bytes | None: ...


class KafkaConsumerLike(Protocol):
    """The part of a confluent-kafka consumer this source uses."""

    def subscribe(self, topics: list[str]) -> None:
        """Subscribe to topic names or ``^`` patterns."""
        ...

    def consume(self, num_messages: int, timeout: float) -> Sequence[Any]:
        """Return up to ``num_messages`` records."""
        ...

    def commit(self, *, offsets: list[KafkaTopicPartition], asynchronous: Literal[False]) -> object:
        """Commit offsets and wait for the broker."""
        ...

    def close(self) -> None:
        """Leave the group and release resources."""
        ...


class KafkaEventSource:
    """Reads raw messages from topics matching a pattern."""

    def __init__(self, consumer: KafkaConsumerLike, pattern: str, max_messages: int) -> None:
        """Subscribe ``consumer`` to ``pattern`` and poll at most ``max_messages`` at a time."""
        self._consumer = consumer
        self._max_messages = max_messages
        consumer.subscribe([pattern])

    def poll(self, timeout: float) -> Sequence[RawMessage]:
        """Return the next messages, skipping benign broker notifications.

        Raises:
            RuntimeError: The broker reported an error other than a missing
                topic or the end of a partition.

        """
        records = self._consumer.consume(self._max_messages, timeout)
        return [_to_raw(record) for record in records if not _is_benign(record)]

    def commit(self, offsets: Mapping[TopicPartition, int]) -> None:
        """Commit synchronously the next offset to read of each partition."""
        targets = [KafkaTopicPartition(p.topic, p.partition, o) for p, o in offsets.items()]
        self._consumer.commit(offsets=targets, asynchronous=False)

    def close(self) -> None:
        """Close the consumer without committing."""
        self._consumer.close()


def _is_benign(record: _Record) -> bool:
    error = record.error()
    if error is None:
        return False
    if error.code() in _BENIGN:
        return True
    msg = f"kafka error: {error}"
    raise RuntimeError(msg)


def _to_raw(record: _Record) -> RawMessage:
    topic = _required(record.topic(), "topic")
    partition = _required(record.partition(), "partition")
    offset = _required(record.offset(), "offset")
    return RawMessage(topic, partition, offset, record.key(), record.value())


def _required[T](value: T | None, name: str) -> T:
    if value is None:
        msg = f"kafka record has no {name}"
        raise RuntimeError(msg)
    return value
