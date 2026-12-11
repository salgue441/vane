"""Publishing telemetry to the broker."""

import json
from collections.abc import Callable

import pytest

from vane_replayer.adapters.kafka_publisher import KafkaTelemetryPublisher
from vane_replayer.domain.telemetry import Sample
from vane_replayer.ports.telemetry import PublishError

SAMPLE = Sample(0, "vane.telemetry.car", "s:d", {"speed_kph": 300})


class FakeProducer:
    def __init__(self, full: int = 0, undelivered: int = 0, error: str | None = None) -> None:
        self.full = full
        self.undelivered = undelivered
        self.error = error
        self.sent: list[tuple[str, bytes, bytes]] = []
        self.polls: list[float] = []
        self._callbacks: list[Callable[[object, object], None]] = []

    def produce(
        self,
        topic: str,
        *,
        key: bytes,
        value: bytes,
        on_delivery: Callable[[object, object], None],
    ) -> None:
        if self.full:
            self.full -= 1
            raise BufferError
        self.sent.append((topic, key, value))
        self._callbacks.append(on_delivery)

    def poll(self, timeout: float) -> int:
        self.polls.append(timeout)
        return 0

    def flush(self, timeout: float) -> int:
        del timeout
        for callback in self._callbacks:
            callback(self.error, None)
        self._callbacks.clear()
        return self.undelivered


def test_a_sample_is_sent_as_json_keyed_by_session_and_driver() -> None:
    producer = FakeProducer()
    publisher = KafkaTelemetryPublisher(producer)

    publisher.publish(SAMPLE)
    publisher.flush()

    [(topic, key, value)] = producer.sent
    assert (topic, key, json.loads(value)) == ("vane.telemetry.car", b"s:d", {"speed_kph": 300})


def test_a_full_queue_is_waited_for() -> None:
    producer = FakeProducer(full=2)

    KafkaTelemetryPublisher(producer).publish(SAMPLE)

    assert len(producer.sent) == 1
    assert len([p for p in producer.polls if p > 0]) == 2


@pytest.mark.parametrize("producer", [FakeProducer(undelivered=3), FakeProducer(error="gone")])
def test_a_flush_that_does_not_deliver_everything_fails(producer: FakeProducer) -> None:
    publisher = KafkaTelemetryPublisher(producer)
    publisher.publish(SAMPLE)

    with pytest.raises(PublishError):
        publisher.flush()
