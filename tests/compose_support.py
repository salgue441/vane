"""Running the Compose stack in isolation, shared by integration and end-to-end tests.

Every run gets its own project name, free loopback ports and a free subnet, so
it never collides with a stack started by hand.
"""

import ipaddress
import os
import secrets
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO / "infra" / "compose.yaml"
ENV_EXAMPLE = REPO / ".env.example"


def read_env_file(path: Path) -> dict[str, str]:
    """Read the ``KEY=value`` lines of an env file."""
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


def compose(
    project: str, env_file: Path, *args: str, timeout: int
) -> subprocess.CompletedProcess[str]:
    """Run ``docker compose`` on the core profile of one project."""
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
    env = {**os.environ, **read_env_file(env_file)}
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, check=False, env=env
    )


def isolated_env() -> dict[str, str]:
    """Return the example environment moved to free ports and a free subnet."""
    env = read_env_file(ENV_EXAMPLE)
    env["VANE_PG_PORT"] = str(_free_port())
    env["VANE_KAFKA_PORT"] = str(_free_port())
    env["VANE_S3_PORT"] = str(_free_port())
    env["VANE_PROMETHEUS_PORT"] = str(_free_port())
    env["VANE_GRAFANA_PORT"] = str(_free_port())
    env["VANE_PG_DSN"] = (
        f"postgresql://{env['VANE_PG_USER']}:{env['VANE_PG_PASSWORD']}"
        f"@127.0.0.1:{env['VANE_PG_PORT']}/{env['VANE_PG_DB']}"
    )
    env["VANE_KAFKA_BOOTSTRAP"] = f"127.0.0.1:{env['VANE_KAFKA_PORT']}"
    env["VANE_S3_ENDPOINT"] = f"http://127.0.0.1:{env['VANE_S3_PORT']}"
    env["VANE_SUBNET"] = _free_subnet()
    return env


def require_docker() -> None:
    """Skip the calling test when there is no reachable Docker daemon."""
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    if subprocess.run(["docker", "info"], capture_output=True, check=False).returncode != 0:
        pytest.skip("the docker daemon is not reachable")
