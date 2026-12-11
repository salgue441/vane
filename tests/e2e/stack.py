"""A disposable copy of the whole stack on the fixture weekend, shared by the e2e tests."""

import json
import os
import shutil
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from tests.compose_support import REPO, compose, isolated_env, require_docker
from vane_runner.snapshots import resolve_current

CYCLE_SECONDS = 5
UP_TIMEOUT_SECONDS = 900
REPLAY_TIMEOUT_SECONDS = 300
SNAPSHOT_TIMEOUT_SECONDS = 180


@dataclass(frozen=True)
class Deployment:
    """A running stack, the directory its snapshots appear in, and its environment."""

    run: Callable[..., str]
    snapshots: Path
    env: Mapping[str, str]


def _write_config(target: Path, replayer: Mapping[str, Any]) -> None:
    """Copy the committed settings, with a short runner interval and replayer overrides."""
    shutil.copytree(REPO / "config", target)
    _override(target / "pipeline-runner.yaml", {"interval_seconds": CYCLE_SECONDS})
    _override(target / "replayer.yaml", replayer)


def _override(path: Path, values: Mapping[str, Any]) -> None:
    settings = yaml.safe_load(path.read_text(encoding="utf-8")) | dict(values)
    path.write_text(yaml.safe_dump(settings), encoding="utf-8")


@contextmanager
def deployed(
    workdir: Path, *, profiles: tuple[str, ...] = (), replayer: Mapping[str, Any] | None = None
) -> Iterator[Deployment]:
    """Build and start an isolated stack; remove it and its volumes afterwards."""
    require_docker()
    snapshots = workdir / "snapshots"
    snapshots.mkdir()
    _write_config(workdir / "config", replayer or {})
    env = isolated_env() | {
        "VANE_REPLAYER_DUMP_DIR": "/fixture",
        "VANE_SNAPSHOT_HOST_DIR": str(snapshots),
        "VANE_CONFIG_HOST_DIR": str(workdir / "config"),
        "VANE_DATA_HOST_DIR": str(workdir),
        "VANE_UID": str(os.getuid()),
        "VANE_GID": str(os.getgid()),
    }
    env_file = workdir / "env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in env.items()))
    project = f"vane-e2e-{uuid.uuid4().hex[:8]}"
    selected = [arg for profile in profiles for arg in ("--profile", profile)]

    def run(*args: str, timeout: int = 60) -> str:
        done = compose(project, env_file, *selected, *args, timeout=timeout)
        if done.returncode != 0:
            logs = compose(project, env_file, *selected, "logs", "--tail", "80", timeout=60).stdout
            pytest.fail(f"compose {' '.join(args)} failed:\n{done.stderr}\n{logs}")
        return done.stdout

    try:
        run("up", "-d", "--build", "--wait", "--wait-timeout", "600", timeout=UP_TIMEOUT_SECONDS)
        yield Deployment(run=run, snapshots=snapshots, env=env)
    finally:
        print(compose(project, env_file, *selected, "logs", "--tail", "40", timeout=60).stdout)
        compose(project, env_file, *selected, "down", "-v", "--remove-orphans", timeout=180)


def wait_for[T](what: str, probe: Callable[[], T | None], timeout: float) -> T:
    """Poll ``probe`` until it returns something, or fail the test."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = probe()
        if found is not None:
            return found
        time.sleep(2)
    pytest.fail(f"timed out after {timeout:.0f}s waiting for {what}")


def replay_finished(deployment: Deployment) -> bool | None:
    """Return True once the replayer has played the whole fixture."""
    marker = "test -f /run/vane/done && echo done || true"
    return True if "done" in deployment.run("exec", "-T", "replayer", "sh", "-c", marker) else None


def query(snapshots: Path, sql: str, *parameters: object) -> list[tuple[Any, ...]]:
    """Run ``sql`` on the currently published snapshot."""
    database = resolve_current(snapshots).database_path
    with duckdb.connect(str(database), read_only=True) as connection:
        return connection.execute(sql, list(parameters)).fetchall()


def read_health(snapshots: Path) -> dict[str, Any] | None:
    """Return ``health.json``, or ``None`` before anything was published."""
    if not (snapshots / "CURRENT").is_file() or not (snapshots / "health.json").is_file():
        return None
    health: dict[str, Any] = json.loads((snapshots / "health.json").read_text(encoding="utf-8"))
    return health
