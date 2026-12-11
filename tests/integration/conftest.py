"""Session-scoped Compose stack shared by the infrastructure integration tests.

The stack is started once under a unique project name, on free loopback ports
and a free subnet (through ``VANE_SUBNET``), and always torn down with its
volumes. Only the infrastructure services are started: the application
containers replay data and consume topics, which would interfere with the
tests that drive those streams themselves.
"""

import ipaddress
import json
import os
import secrets
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from confluent_kafka import Consumer

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO / "infra" / "compose.yaml"
ENV_EXAMPLE = REPO / ".env.example"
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


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key] = value
    return values


def _free_port() -> int:
    """Pick a free loopback port below the ephemeral range, so it is not handed out again."""
    for _ in range(100):
        port = 20000 + secrets.randbelow(10000)
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    msg = "no free loopback port found"
    raise RuntimeError(msg)


def _used_subnets() -> list[ipaddress.IPv4Network]:
    ids = subprocess.run(
        ["docker", "network", "ls", "-q"], capture_output=True, text=True, check=True
    ).stdout.split()
    if not ids:
        return []
    fmt = "{{range .IPAM.Config}}{{.Subnet}} {{end}}"
    out = subprocess.run(
        ["docker", "network", "inspect", "--format", fmt, *ids],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [ipaddress.IPv4Network(tok) for tok in out.split() if ":" not in tok]


def _free_subnet() -> str:
    used = _used_subnets()
    for _ in range(200):
        candidate = ipaddress.IPv4Network(
            f"10.{secrets.randbelow(100) + 100}.{secrets.randbelow(256)}.0/24"
        )
        if not any(candidate.overlaps(net) for net in used):
            return str(candidate)
    msg = "no free /24 subnet found for the test network"
    raise RuntimeError(msg)


def _compose(
    project: str, env_file: Path, *args: str, timeout: int
) -> subprocess.CompletedProcess[str]:
    # Compose gives the process environment precedence over --env-file, and some
    # libraries load a local .env into it, so the file's values are passed
    # explicitly to win over anything inherited.
    cmd = [
        "docker",
        "compose",
        "-p",
        project,
        "--env-file",
        str(env_file),
        "-f",
        str(COMPOSE_FILE),
        "--profile",
        "core",
        *args,
    ]
    env = {**os.environ, **_read_env_file(env_file)}
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False, env=env
    )


def _test_env() -> dict[str, str]:
    env = _read_env_file(ENV_EXAMPLE)
    env["VANE_PG_PORT"] = str(_free_port())
    env["VANE_KAFKA_PORT"] = str(_free_port())
    env["VANE_S3_PORT"] = str(_free_port())
    env["VANE_PG_DSN"] = (
        f"postgresql://{env['VANE_PG_USER']}:{env['VANE_PG_PASSWORD']}"
        f"@127.0.0.1:{env['VANE_PG_PORT']}/{env['VANE_PG_DB']}"
    )
    env["VANE_KAFKA_BOOTSTRAP"] = f"127.0.0.1:{env['VANE_KAFKA_PORT']}"
    env["VANE_S3_ENDPOINT"] = f"http://127.0.0.1:{env['VANE_S3_PORT']}"
    env["VANE_SUBNET"] = _free_subnet()
    return env


@pytest.fixture(scope="session")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    """Start the core Compose stack and wait until every healthcheck passes."""
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    if subprocess.run(["docker", "info"], capture_output=True, check=False).returncode != 0:
        pytest.skip("the docker daemon is not reachable")

    workdir = tmp_path_factory.mktemp("stack")
    env = _test_env()
    env_file = workdir / "env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    project = f"vane-it-{uuid.uuid4().hex[:8]}"
    try:
        up = _compose(
            project, env_file, "up", "-d", "--wait", *INFRASTRUCTURE, timeout=UP_TIMEOUT_SECONDS
        )
        if up.returncode != 0:
            logs = _compose(project, env_file, "logs", "--tail", "60", timeout=60)
            pytest.fail(f"compose up failed:\n{up.stderr}\n{logs.stdout}")
        yield Stack(project=project, env=env)
    finally:
        _compose(project, env_file, "down", "-v", "--remove-orphans", timeout=180)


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
