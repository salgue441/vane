"""Telemetry publisher over confluent-kafka."""

import json
from collections.abc import Callable
from typing import Any, Protocol

from vane_replayer.domain.telemetry import Sample
from vane_replayer.ports.telemetry import PublishError

_QUEUE_WAIT_SECONDS = 0.5
_FLUSH_TIMEOUT_SECONDS = 60.0


class ProducerLike(Protocol):
    """The part of a confluent-kafka producer the publisher uses."""

    def produce(
        self,
        topic: str,
        *,
        key: bytes,
        value: bytes,
        on_delivery: Callable[[Any, Any], None],
    ) -> None:
        """Queue a message."""
        ...

    def poll(self, timeout: float) -> int:
        """Serve delivery reports."""
        ...

    def flush(self, timeout: float) -> int:
        """Wait for deliveries; return how many are still queued."""
        ...


def producer_config(bootstrap: str) -> dict[str, Any]:
    """Return the confluent-kafka settings of the telemetry producer."""
    return {
        "bootstrap.servers": bootstrap,
        "enable.idempotence": True,
        "linger.ms": 50,
        "compression.type": "lz4",
        "queue.buffering.max.kbytes": 32_768,
    }


class KafkaTelemetryPublisher:
    """Publishes each sample as a JSON message keyed by session and driver."""

    def __init__(self, producer: ProducerLike) -> None:
        """Send through ``producer``."""
        self._producer = producer
        self._failure: str | None = None

    def publish(self, sample: Sample) -> None:
        """Queue a message, waiting while the producer's queue is full."""
        body = json.dumps(sample.value, separators=(",", ":")).encode()
        while True:
            try:
                self._producer.produce(
                    sample.topic,
                    key=sample.key.encode(),
                    value=body,
                    on_delivery=self._delivered,
                )
                break
            except BufferError:
                self._producer.poll(_QUEUE_WAIT_SECONDS)
        self._producer.poll(0)

    def flush(self) -> None:
        """Wait for every queued message.

        Raises:
            PublishError: The broker refused a message or did not answer.

        """
        waiting = self._producer.flush(_FLUSH_TIMEOUT_SECONDS)
        if self._failure:
            raise PublishError(f"telemetry was not delivered: {self._failure}")
        if waiting:
            raise PublishError(f"{waiting} telemetry messages were not delivered in time")

    def _delivered(self, error: object, _message: object) -> None:
        if error is not None:
            self._failure = str(error)
