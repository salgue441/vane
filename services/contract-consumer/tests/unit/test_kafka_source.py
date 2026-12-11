from typing import Any

import pytest
from confluent_kafka import KafkaError

from vane_consumer.adapters.kafka_source import KafkaEventSource, consumer_config, topic_regex
from vane_consumer.domain.messages import RawMessage, TopicPartition


class FakeError:
    def __init__(self, code: int) -> None:
        self._code = code

    def code(self) -> int:
        return self._code

    def __str__(self) -> str:
        return f"error {self._code}"


class FakeRecord:
    def __init__(
        self,
        topic: str = "vane.f1.circuits",
        partition: int = 0,
        offset: int = 0,
        key: bytes | None = None,
        value: bytes | None = b"{}",
        error: FakeError | None = None,
    ) -> None:
        self._fields = (topic, partition, offset, key, value)
        self._error = error

    def error(self) -> FakeError | None:
        return self._error

    def topic(self) -> str:
        return self._fields[0]

    def partition(self) -> int:
        return self._fields[1]

    def offset(self) -> int:
        return self._fields[2]

    def key(self) -> bytes | None:
        return self._fields[3]

    def value(self) -> bytes | None:
        return self._fields[4]


class FakeConsumer:
    def __init__(self, records: list[FakeRecord] | None = None) -> None:
        self.records = records or []
        self.subscribed: list[str] = []
        self.consume_args: tuple[int, float] | None = None
        self.commit_args: dict[str, Any] = {}
        self.closed = False

    def subscribe(self, topics: list[str]) -> None:
        self.subscribed = topics

    def consume(self, num_messages: int, timeout: float) -> list[FakeRecord]:
        self.consume_args = (num_messages, timeout)
        return self.records

    def commit(self, **kwargs: Any) -> None:
        self.commit_args = kwargs

    def close(self) -> None:
        self.closed = True


def make(consumer: FakeConsumer, max_messages: int = 50) -> KafkaEventSource:
    return KafkaEventSource(consumer, "^vane\\.f1\\..*", max_messages)


def test_the_source_subscribes_by_pattern() -> None:
    consumer = FakeConsumer()
    make(consumer)
    assert consumer.subscribed == ["^vane\\.f1\\..*"]


def test_the_topic_regex_escapes_the_prefix() -> None:
    assert topic_regex("vane.f1.") == "^vane\\.f1\\..*"


def test_poll_converts_records_to_raw_messages() -> None:
    consumer = FakeConsumer([FakeRecord(partition=2, offset=9, key=b"k", value=b"v")])
    messages = make(consumer, 7).poll(0.5)
    assert messages == [RawMessage("vane.f1.circuits", 2, 9, b"k", b"v")]
    assert consumer.consume_args == (7, 0.5)


def test_a_null_value_is_kept_as_none() -> None:
    messages = make(FakeConsumer([FakeRecord(value=None)])).poll(0.1)
    assert messages[0].value is None


def test_an_empty_poll_returns_nothing() -> None:
    assert make(FakeConsumer()).poll(0.1) == []


@pytest.mark.parametrize("code", [KafkaError._PARTITION_EOF, KafkaError.UNKNOWN_TOPIC_OR_PART])
def test_benign_errors_are_skipped(code: int) -> None:
    consumer = FakeConsumer([FakeRecord(error=FakeError(code)), FakeRecord(offset=1)])
    assert [m.offset for m in make(consumer).poll(0.1)] == [1]


def test_other_errors_are_raised() -> None:
    consumer = FakeConsumer([FakeRecord(error=FakeError(KafkaError._ALL_BROKERS_DOWN))])
    with pytest.raises(RuntimeError, match="error"):
        make(consumer).poll(0.1)


def test_commit_is_synchronous_and_names_the_next_offsets() -> None:
    consumer = FakeConsumer()
    make(consumer).commit({TopicPartition("vane.f1.circuits", 1): 5})
    offsets = consumer.commit_args["offsets"]
    assert consumer.commit_args["asynchronous"] is False
    assert [(o.topic, o.partition, o.offset) for o in offsets] == [("vane.f1.circuits", 1, 5)]


def test_close_closes_the_consumer() -> None:
    consumer = FakeConsumer()
    make(consumer).close()
    assert consumer.closed


def test_the_consumer_config_disables_auto_commit_and_refreshes_metadata_quickly() -> None:
    config = consumer_config("broker:9092", "group-a")
    assert config["bootstrap.servers"] == "broker:9092"
    assert config["group.id"] == "group-a"
    assert config["enable.auto.commit"] is False
    assert config["auto.offset.reset"] == "earliest"
    assert config["topic.metadata.refresh.interval.ms"] == 1000
