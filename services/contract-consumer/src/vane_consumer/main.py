"""Composition root: the only module that builds concrete adapters."""

import argparse
import logging
import os
import sys
import threading
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from confluent_kafka import Consumer, Producer

from vane_config.adapters.process import heartbeat_from, polling_from
from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.store import SettingsStore
from vane_consumer.adapters.clock import SystemClock
from vane_consumer.adapters.dlq import (
    CompositeDeadLetterSink,
    KafkaDeadLetterSink,
    S3DeadLetterSink,
)
from vane_consumer.adapters.kafka_source import KafkaEventSource, consumer_config, topic_regex
from vane_consumer.adapters.parquet import ParquetEncoder
from vane_consumer.adapters.prometheus import PrometheusMetrics
from vane_consumer.adapters.s3_replay import (
    Boto3Bucket,
    S3DlqArchive,
    S3LapHistory,
    S3ReplayLanding,
)
from vane_consumer.adapters.s3_sink import S3ParquetSink
from vane_consumer.adapters.shutdown import install_stop_handlers
from vane_consumer.app.dlq_replay import DlqReplay, ReplayReport
from vane_consumer.app.ingest import IngestDeps, IngestService
from vane_consumer.app.runner import run
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.replay import DroppedColumns, Revalidator
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.ports.metrics import ConsumerMetrics, NullMetrics
from vane_contracts.catalog import default_registry

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

SETTINGS_FILE = "contract-consumer.yaml"
_S3_REGION = "us-east-1"

logger = logging.getLogger(__name__)


class MissingEnvironmentError(LookupError):
    """A required environment variable is not set."""


@dataclass(frozen=True, slots=True)
class ServiceEnvironment:
    """Endpoints and credentials, taken from environment variables."""

    kafka_bootstrap: str
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str


def read_environment(env: Mapping[str, str]) -> ServiceEnvironment:
    """Read the service environment.

    Raises:
        MissingEnvironmentError: A required variable is not set.

    """

    def required(name: str) -> str:
        try:
            return env[name]
        except KeyError:
            msg = f"environment variable {name} is not set"
            raise MissingEnvironmentError(msg) from None

    return ServiceEnvironment(
        kafka_bootstrap=required("VANE_KAFKA_BOOTSTRAP"),
        s3_endpoint=required("VANE_S3_ENDPOINT"),
        s3_access_key=required("VANE_S3_ACCESS_KEY"),
        s3_secret_key=required("VANE_S3_SECRET_KEY"),
        s3_bucket=env.get("VANE_S3_BUCKET", "bronze"),
    )


def s3_client(env: ServiceEnvironment) -> "S3Client":
    """Build a path-style S3 client for the configured endpoint."""
    return boto3.client(
        "s3",
        endpoint_url=env.s3_endpoint,
        aws_access_key_id=env.s3_access_key,
        aws_secret_access_key=env.s3_secret_key,
        region_name=_S3_REGION,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def replay_dead_letters(env: ServiceEnvironment, drop: Sequence[str]) -> ReplayReport:
    """Re-validate the dead-letter queue and land what passes.

    Raises:
        ValueError: A column in ``drop`` cannot be dropped.

    """
    registry = default_registry()
    dropped = DroppedColumns.parse(drop, registry)
    bucket = Boto3Bucket(s3_client(env), env.s3_bucket)
    revalidator = Revalidator(registry, Normaliser.from_registry(registry), dropped)
    return DlqReplay(
        S3DlqArchive(bucket),
        S3ReplayLanding(bucket, ParquetEncoder.from_registry(registry)),
        S3LapHistory(bucket),
        revalidator,
    ).run()


def build_service(
    env: ServiceEnvironment,
    store: SettingsStore[ConsumerSettings],
    metrics: ConsumerMetrics | None = None,
) -> IngestService:
    """Build the ingest service with Kafka, S3 and system clock adapters.

    Nothing connects until the first poll, so building is cheap and safe.
    """
    settings = store.current()
    registry = default_registry()
    s3 = s3_client(env)
    consumer = Consumer(consumer_config(env.kafka_bootstrap, settings.group_id))
    producer = Producer({"bootstrap.servers": env.kafka_bootstrap, "enable.idempotence": True})
    deps = IngestDeps(
        source=KafkaEventSource(
            consumer,
            topic_regex(settings.topic_prefix, settings.telemetry_topic_prefix),
            settings.poll_max_messages,
        ),
        bronze=S3ParquetSink(s3, env.s3_bucket, ParquetEncoder.from_registry(registry)),
        dead_letters=CompositeDeadLetterSink(
            KafkaDeadLetterSink(producer, settings.dlq_topic),
            S3DeadLetterSink(s3, env.s3_bucket),
        ),
        clock=SystemClock(),
        registry=registry,
        normaliser=Normaliser.from_registry(registry),
        metrics=metrics or NullMetrics(),
    )
    return IngestService(deps, store)


def serve(
    env: ServiceEnvironment,
    config_dir: Path,
    stop: threading.Event,
    process_env: Mapping[str, str] = os.environ,
) -> int:
    """Run the consumer until ``stop`` is set; return the process exit code.

    ``process_env`` supplies ``VANE_CONFIG_POLL``, ``VANE_HEARTBEAT_FILE`` and
    ``VANE_METRICS_PORT`` (serve Prometheus metrics there; unset: do not).
    """
    path = config_dir / SETTINGS_FILE
    store = SettingsStore(ConsumerSettings, YamlFileSource(path))
    watcher = start_watching(store, path, poll=polling_from(process_env))
    restore_sighup = install_sighup(store)
    metrics = PrometheusMetrics()
    port = process_env.get("VANE_METRICS_PORT")
    try:
        with metrics.serving(int(port)) if port else nullcontext():
            service = build_service(env, store, metrics)
            return run(service, stop.is_set, heartbeat_from(process_env))
    finally:
        restore_sighup()
        watcher.stop()


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser. Without a command the consumer runs."""
    parser = argparse.ArgumentParser(prog="vane-consumer", description=__doc__)
    commands = parser.add_subparsers(dest="command")
    replay = commands.add_parser(
        "dlq-replay", help="land the dead letters that pass the current contracts"
    )
    replay.add_argument(
        "--drop-column",
        action="append",
        default=[],
        metavar="STREAM.COLUMN",
        help="a column the source no longer has; ignore it in old events (repeatable)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of ``vane-consumer``."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        env = read_environment(os.environ)
    except MissingEnvironmentError as error:
        print(error, file=sys.stderr)
        return 2
    if args.command == "dlq-replay":
        return _dlq_replay(env, tuple(args.drop_column))
    stop = threading.Event()
    restore = install_stop_handlers(stop)
    try:
        return serve(env, Path(os.environ.get("VANE_CONFIG_DIR", "config/")), stop)
    finally:
        restore()


def _dlq_replay(env: ServiceEnvironment, drop: Sequence[str]) -> int:
    try:
        report = replay_dead_letters(env, drop)
    except ValueError as error:
        print(f"vane-consumer: {error}", file=sys.stderr)
        return 2
    print("\n".join(report.lines()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
