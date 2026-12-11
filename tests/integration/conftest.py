"""Session-scoped Compose stack shared by the infrastructure integration tests.

The stack is started once under a unique project name, on free loopback ports
and a free subnet (through ``VANE_SUBNET``), and always torn down with its
volumes. Only the infrastructure services are started: the application
containers replay data and consume topics, which would interfere with the
tests that drive those streams themselves.
"""

import json
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from confluent_kafka import Consumer

from tests.compose_support import compose, isolated_env, require_docker

UP_TIMEOUT_SECONDS = 420
INFRASTRUCTURE = ("postgres", "redpanda", "object-store", "bucket-init", "debezium-server")


@dataclass(frozen=True)
class Stack:
    """Connection details for a running Compose stack."""

    project: str
    env: dict[str, str]

    @property
    def pg_dsn(self) -> str:
        """Superuser DSN of the operational database."""
        return self.env["VANE_PG_DSN"]

    @property
    def kafka_bootstrap(self) -> str:
        """Host-side Kafka bootstrap address."""
        return self.env["VANE_KAFKA_BOOTSTRAP"]

    @property
    def s3_endpoint(self) -> str:
        """Host-side S3 endpoint URL."""
        return self.env["VANE_S3_ENDPOINT"]

    @property
    def bucket(self) -> str:
        """Name of the bootstrapped bucket."""
        return self.env["VANE_S3_BUCKET"]


@pytest.fixture(scope="session")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    """Start the core Compose stack and wait until every healthcheck passes."""
    require_docker()

    workdir = tmp_path_factory.mktemp("stack")
    env = isolated_env()
    env_file = workdir / "env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    project = f"vane-it-{uuid.uuid4().hex[:8]}"
    try:
        up = compose(
            project, env_file, "up", "-d", "--wait", *INFRASTRUCTURE, timeout=UP_TIMEOUT_SECONDS
        )
        if up.returncode != 0:
            logs = compose(project, env_file, "logs", "--tail", "60", timeout=60)
            pytest.fail(f"compose up failed:\n{up.stderr}\n{logs.stdout}")
        yield Stack(project=project, env=env)
    finally:
        compose(project, env_file, "down", "-v", "--remove-orphans", timeout=180)


@pytest.fixture(scope="session")
def pg(stack: Stack) -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    """Autocommit superuser connection to the operational database."""
    with psycopg.connect(stack.pg_dsn, autocommit=True) as conn:
        yield conn


@dataclass(frozen=True)
class Message:
    """A Kafka record with its JSON key and (possibly null) JSON value."""

    topic: str
    key: dict[str, Any]
    value: dict[str, Any] | None


@pytest.fixture(scope="session")
def collect(stack: Stack) -> Callable[..., list[Message]]:
    """Return a function that reads topics from the beginning until a condition holds.

    After ``done`` first holds, polling continues for ``settle`` more seconds so
    callers can assert that nothing else arrives.
    """

    def _collect(
        topics: list[str],
        done: Callable[[list[Message]], bool],
        timeout: float = 60.0,
        settle: float = 0.0,
    ) -> list[Message]:
        consumer = Consumer(
            {
                "bootstrap.servers": stack.kafka_bootstrap,
                "group.id": f"it-{uuid.uuid4().hex}",
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
                "topic.metadata.refresh.interval.ms": 1000,
            }
        )
        consumer.subscribe(topics)
        messages: list[Message] = []
        deadline = time.monotonic() + timeout
        settle_until: float | None = None
        try:
            while time.monotonic() < deadline:
                if done(messages):
                    settle_until = settle_until or time.monotonic() + settle
                    if time.monotonic() >= settle_until:
                        break
                record = consumer.poll(1.0)
                if record is None or record.error():
                    continue
                raw_value = record.value()
                messages.append(
                    Message(
                        topic=str(record.topic()),
                        key=json.loads(record.key() or b"null"),
                        value=json.loads(raw_value) if raw_value else None,
                    )
                )
        finally:
            consumer.close()
        return messages

    return _collect
