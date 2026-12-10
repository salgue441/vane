"""The broker is reachable from the host on its advertised external listener."""

import uuid

import pytest
from confluent_kafka import Consumer, Producer

from tests.integration.conftest import Stack

pytestmark = pytest.mark.integration


def test_produce_and_consume_round_trip_on_external_listener(stack: Stack) -> None:
    topic = f"probe.{uuid.uuid4().hex}"
    producer = Producer({"bootstrap.servers": stack.kafka_bootstrap})
    producer.produce(topic, key=b"k", value=b"v")
    assert producer.flush(30) == 0

    consumer = Consumer(
        {
            "bootstrap.servers": stack.kafka_bootstrap,
            "group.id": f"probe-{uuid.uuid4().hex}",
            "auto.offset.reset": "earliest",
        }
    )
    consumer.subscribe([topic])
    try:
        records = [r for r in (consumer.poll(30) for _ in range(1)) if r is not None]
    finally:
        consumer.close()

    assert [(r.key(), r.value()) for r in records if not r.error()] == [(b"k", b"v")]
