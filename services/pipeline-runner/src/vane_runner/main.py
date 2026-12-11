"""Composition root and command line of the pipeline runner.

This is the only module that builds concrete adapters.
"""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

import boto3
from botocore.config import Config
from prometheus_client import CollectorRegistry

from vane_config.adapters.process import heartbeat_from, polling_from
from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.errors import InvalidSettingsError
from vane_config.domain.store import SettingsStore
from vane_models.app.settings import ModelSection
from vane_models.ports.anomaly import AnomalyDetector
from vane_models.providers import default_registry
from vane_runner.adapters.dbt_runner import DbtRunnerInvoker
from vane_runner.adapters.dbt_transformer import DbtConfig, DbtTransformer
from vane_runner.adapters.duckdb_laps import DuckDbLapFeatures
from vane_runner.adapters.duckdb_publisher import DuckDbPublisher
from vane_runner.adapters.event_shutdown import EventShutdown, install_stop_signals
from vane_runner.adapters.json_health import JsonHealthStore
from vane_runner.adapters.null_dlq import NullDlqCounter
from vane_runner.adapters.prometheus import PrometheusMetrics
from vane_runner.adapters.s3_dlq import Boto3ObjectReader, S3DlqCounter
from vane_runner.adapters.system_time import SystemClock, TimestampRunIds
from vane_runner.app.cycle import CyclePorts, Scoring, run_cycle
from vane_runner.app.loop import RunLoop
from vane_runner.domain.health import AttemptStatus
from vane_runner.domain.settings import DetectorSettings, RunnerSettings
from vane_runner.ports.dlq import DlqCounter
from vane_runner.ports.laps import LapFeatureReader

_EXPECTED_ERRORS = (OSError, ValueError, InvalidSettingsError)
_CONFIG_NAME = "pipeline-runner.yaml"


@dataclass(frozen=True, slots=True)
class S3Config:
    """Object-store connection taken from the environment."""

    endpoint: str
    access_key: str | None
    secret_key: str | None
    bucket: str


@dataclass(frozen=True, slots=True)
class Environment:
    """Process configuration taken from environment variables."""

    snapshot_dir: Path
    config_dir: Path
    dbt_project_dir: Path
    dbt_profiles_dir: Path
    s3: S3Config | None
    poll: bool
    beat: Callable[[], None]
    metrics_port: int | None


type PortsFactory = Callable[[Environment, RunnerSettings], CyclePorts]


def environment_from(env: Mapping[str, str]) -> Environment:
    """Read the ``VANE_*`` variables the runner uses.

    ``VANE_SNAPSHOT_DIR`` (``var/snapshots``), ``VANE_CONFIG_DIR``
    (``config``), ``VANE_DBT_PROJECT_DIR`` (``warehouse``),
    ``VANE_DBT_PROFILES_DIR`` (the project directory) and, to count dead
    letters, ``VANE_S3_ENDPOINT`` with ``VANE_S3_ACCESS_KEY``,
    ``VANE_S3_SECRET_KEY`` and ``VANE_S3_BUCKET`` (``bronze``). Also
    ``VANE_CONFIG_POLL`` (poll the settings file) and ``VANE_HEARTBEAT_FILE``
    (touched around every cycle, for container healthchecks) and
    ``VANE_METRICS_PORT`` (``run`` serves Prometheus metrics there).
    """
    project = Path(env.get("VANE_DBT_PROJECT_DIR", "warehouse"))
    endpoint = env.get("VANE_S3_ENDPOINT")
    port = env.get("VANE_METRICS_PORT")
    return Environment(
        snapshot_dir=Path(env.get("VANE_SNAPSHOT_DIR", "var/snapshots")),
        config_dir=Path(env.get("VANE_CONFIG_DIR", "config")),
        dbt_project_dir=project,
        dbt_profiles_dir=Path(env.get("VANE_DBT_PROFILES_DIR", str(project))),
        s3=S3Config(
            endpoint,
            env.get("VANE_S3_ACCESS_KEY"),
            env.get("VANE_S3_SECRET_KEY"),
            env.get("VANE_S3_BUCKET", "bronze"),
        )
        if endpoint
        else None,
        poll=polling_from(env),
        beat=heartbeat_from(env),
        metrics_port=int(port) if port else None,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(prog="vane-runner", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("once", help="run one cycle and exit non-zero if it failed")
    commands.add_parser("run", help="run cycles every interval until SIGTERM or SIGINT")
    return parser


def _dlq_counter(s3: S3Config | None) -> DlqCounter:
    if s3 is None:
        return NullDlqCounter()
    client = boto3.client(
        "s3",
        endpoint_url=s3.endpoint,
        aws_access_key_id=s3.access_key,
        aws_secret_access_key=s3.secret_key,
        config=Config(s3={"addressing_style": "path"}),
    )
    return S3DlqCounter(Boto3ObjectReader(client, s3.bucket))


def _scoring(laps: LapFeatureReader, settings: RunnerSettings) -> Scoring:
    """Build the configured detectors, failing now if one cannot be built."""
    registry = default_registry()

    def detector(chosen: DetectorSettings) -> AnomalyDetector:
        section = ModelSection(provider=chosen.provider, options=chosen.options)
        return registry.create_detector(section, os.environ)

    detector(settings.detectors.laps)
    return Scoring(
        laps,
        detector(settings.detectors.dlq_rate),
        lambda: detector(settings.detectors.laps),
    )


def build_ports(environment: Environment, settings: RunnerSettings) -> CyclePorts:
    """Build the real adapters for one process."""
    dbt = DbtConfig(
        project_dir=environment.dbt_project_dir,
        profiles_dir=environment.dbt_profiles_dir,
        work_dir=environment.snapshot_dir / "work",
        gold_schema=settings.gold_schema,
        variables=settings.dbt_vars,
    )
    publisher = DuckDbPublisher(
        environment.snapshot_dir, dbt.work_db, dbt.target_dir / "manifest.json", dbt.gold_schema
    )
    clock = SystemClock()
    return CyclePorts(
        transformer=DbtTransformer(dbt, DbtRunnerInvoker()),
        publisher=publisher,
        health=JsonHealthStore(environment.snapshot_dir),
        dlq=_dlq_counter(environment.s3),
        clock=clock,
        run_ids=TimestampRunIds(clock),
        scoring=_scoring(DuckDbLapFeatures(dbt.work_db), settings),
    )


@contextmanager
def _watched_settings(environment: Environment) -> Iterator[SettingsStore[RunnerSettings]]:
    config_path = environment.config_dir / _CONFIG_NAME
    store = SettingsStore(RunnerSettings, YamlFileSource(config_path))
    watcher = start_watching(store, config_path, poll=environment.poll)
    restore_sighup = install_sighup(store)
    try:
        yield store
    finally:
        restore_sighup()
        watcher.stop()


def _once(environment: Environment, ports_factory: PortsFactory) -> int:
    settings = SettingsStore(
        RunnerSettings, YamlFileSource(environment.config_dir / _CONFIG_NAME)
    ).current()
    ports = ports_factory(environment, settings)
    result = run_cycle(ports, settings.keep_snapshots, settings.anomaly)
    if result.status is AttemptStatus.FAILED:
        print(f"cycle {result.run_id} failed: {result.error}", file=sys.stderr)
        return 1
    print(f"cycle {result.run_id} success: {len(result.row_counts)} gold tables published")
    return 0


def _metrics(ports: CyclePorts) -> PrometheusMetrics:
    """Build the metrics, knowing the age of a snapshot published before a restart."""
    metrics = PrometheusMetrics(CollectorRegistry(), SystemClock().now)
    health = ports.health.read()
    if health and health.last_success:
        metrics.published(health.last_success.finished_at)
    return metrics


def _run(environment: Environment, ports_factory: PortsFactory) -> int:
    with _watched_settings(environment) as store:
        ports = ports_factory(environment, store.current())
        metrics = _metrics(ports)
        ports = replace(ports, metrics=metrics)
        shutdown = EventShutdown()
        restore_signals = install_stop_signals(shutdown)
        port = environment.metrics_port
        try:
            with metrics.serving(port) if port is not None else nullcontext():
                loop = RunLoop(ports, store.current, SystemClock(), shutdown, environment.beat)
                cycles = loop.run()
        finally:
            restore_signals()
    print(f"stopped after {cycles} cycles")
    return 0


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    ports_factory: PortsFactory = build_ports,
) -> int:
    """Run the runner's command line.

    Args:
        argv: Arguments after the program name; defaults to ``sys.argv``.
        env: Environment variables; defaults to ``os.environ``.
        ports_factory: Builds the cycle's collaborators from the environment
            and the start-up settings.

    Returns:
        The process exit status.

    """
    args = build_parser().parse_args(argv)
    environment = environment_from(os.environ if env is None else env)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        if args.command == "once":
            return _once(environment, ports_factory)
        return _run(environment, ports_factory)
    except _EXPECTED_ERRORS as error:
        print(f"vane-runner: {error}", file=sys.stderr)
        return 1


def run() -> None:
    """Console script entry point."""
    raise SystemExit(main())
