"""Composition root and command line of the replayer.

This is the only module that builds concrete adapters.
"""

import argparse
import logging
import os
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import psycopg
from confluent_kafka import Producer

from vane_config.adapters.process import heartbeat_from, polling_from
from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.errors import InvalidSettingsError
from vane_config.domain.store import SettingsStore
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.http_client import UrllibHttpClient
from vane_replayer.adapters.kafka_publisher import KafkaTelemetryPublisher, producer_config
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.adapters.openf1_http import OpenF1Client
from vane_replayer.adapters.postgres_progress import PostgresProgressStore
from vane_replayer.adapters.postgres_store import PostgresStore
from vane_replayer.adapters.system_time import SystemClock, SystemSleeper
from vane_replayer.app.backfill import Backfill
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch import ChecksumMismatchError, fetch_dump, latest_dump_dir
from vane_replayer.app.fetch_telemetry import fetch_telemetry
from vane_replayer.app.live import LiveReplay
from vane_replayer.app.recordings import Recording, load_recordings
from vane_replayer.domain.chaos import Fault
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.ports.http import HttpClient
from vane_replayer.ports.openf1 import OpenF1Api, OpenF1Error
from vane_replayer.ports.telemetry import TelemetryPublisher

type HttpFactory = Callable[[str], HttpClient]
type OpenF1Factory = Callable[[str], OpenF1Api]

OPENF1_CACHE = "openf1"
"""Directory of the telemetry recordings inside ``VANE_DATA_DIR``."""

_EXPECTED_ERRORS = (
    OSError,
    ValueError,
    LookupError,
    ChecksumMismatchError,
    InvalidSettingsError,
    OpenF1Error,
    psycopg.Error,
)


@dataclass(frozen=True, slots=True)
class Environment:
    """Process configuration taken from environment variables."""

    data_dir: Path
    config_dir: Path
    pg_dsn: str | None
    dump_dir: Path | None
    poll: bool
    beat: Callable[[], None]
    kafka_bootstrap: str | None = None


def environment_from(env: Mapping[str, str]) -> Environment:
    """Read the ``VANE_*`` variables the replayer uses.

    ``VANE_DATA_DIR`` (``data``), ``VANE_CONFIG_DIR`` (``config``),
    ``VANE_PG_DSN``, ``VANE_DUMP_DIR`` (a CSV directory used instead of the
    latest fetched dump, e.g. the committed fixture), ``VANE_CONFIG_POLL``
    (poll the settings file), ``VANE_HEARTBEAT_FILE`` (touched while working,
    for container healthchecks) and ``VANE_KAFKA_BOOTSTRAP`` (where telemetry
    is published).
    """
    dump_dir = env.get("VANE_DUMP_DIR")
    return Environment(
        data_dir=Path(env.get("VANE_DATA_DIR", "data")),
        config_dir=Path(env.get("VANE_CONFIG_DIR", "config")),
        pg_dsn=env.get("VANE_PG_DSN"),
        dump_dir=Path(dump_dir) if dump_dir else None,
        poll=polling_from(env),
        beat=heartbeat_from(env),
        kafka_bootstrap=env.get("VANE_KAFKA_BOOTSTRAP"),
    )


def dump_dir_for(args: argparse.Namespace, environment: Environment) -> Path:
    """Pick the CSV directory: ``--dump-dir``, then ``VANE_DUMP_DIR``, then the latest fetch."""
    return args.dump_dir or environment.dump_dir or latest_dump_dir(environment.data_dir)


def user_agent() -> str:
    """Return ``vane/<version>``, sent with every download request."""
    return f"vane/{version('vane-replayer')}"


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(prog="vane-replayer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="download the Jolpica CSV dump into VANE_DATA_DIR")
    helps = {
        "fetch-telemetry": "download the configured races from OpenF1 into VANE_DATA_DIR",
        "backfill": "load reference data and every season before live_season",
        "live": "replay live_season on the simulated clock",
        "run": "backfill, then replay live",
    }
    for name, text in helps.items():
        command = commands.add_parser(name, help=text)
        command.add_argument(
            "--dump-dir", type=Path, help="CSV directory (default: latest fetched)"
        )
    return parser


@dataclass(frozen=True, slots=True)
class Runtime:
    """The adapters a loading command needs."""

    reader: CsvDumpReader
    store: PostgresStore
    progress: PostgresProgressStore
    settings: SettingsStore[ReplayerSettings]
    environment: Environment


def telemetry_for(
    environment: Environment, settings: ReplayerSettings
) -> tuple[dict[str, Recording], TelemetryPublisher | None]:
    """Return the recordings to replay and the publisher of their telemetry.

    Without a recording, or with telemetry disabled, nothing connects to the
    broker; without a broker there is no publisher.
    """
    if not settings.telemetry.enabled:
        return {}, None
    recordings = load_recordings(FileRecordingCache(environment.data_dir / OPENF1_CACHE))
    if not recordings or not environment.kafka_bootstrap:
        return recordings, None
    producer = Producer(producer_config(environment.kafka_bootstrap))
    return recordings, KafkaTelemetryPublisher(producer)


@contextmanager
def _runtime(args: argparse.Namespace, environment: Environment) -> Iterator[Runtime]:
    dump_dir = dump_dir_for(args, environment)
    if not environment.pg_dsn:
        raise ValueError("VANE_PG_DSN is not set")
    config_path = environment.config_dir / "replayer.yaml"
    settings = SettingsStore(ReplayerSettings, YamlFileSource(config_path))
    watcher = start_watching(settings, config_path, poll=environment.poll)
    restore_sighup = install_sighup(settings)
    try:
        with psycopg.connect(environment.pg_dsn, autocommit=True) as connection:
            yield Runtime(
                CsvDumpReader(dump_dir),
                PostgresStore(connection),
                PostgresProgressStore(connection),
                settings,
                environment,
            )
    finally:
        restore_sighup()
        watcher.stop()


def _backfill(runtime: Runtime) -> None:
    report = Backfill(
        runtime.reader, runtime.store, runtime.settings, SystemClock(), runtime.environment.beat
    ).run()
    rows = sum(report.rows.values())
    print(f"backfill: {rows} rows in {report.elapsed_seconds:.1f}s")


def _live(runtime: Runtime) -> None:
    recordings, publisher = telemetry_for(runtime.environment, runtime.settings.current())
    report = LiveReplay(
        reader=runtime.reader,
        store=runtime.store,
        progress=runtime.progress,
        settings=runtime.settings,
        sleeper=SystemSleeper(),
        clock=SystemClock(),
        beat=runtime.environment.beat,
        recordings=recordings,
        publisher=publisher,
    ).run()
    print(
        f"live: {report.sessions} sessions, {report.events} events in {report.elapsed_seconds:.1f}s"
    )
    if recordings:
        print(f"telemetry: {len(recordings)} recordings, {report.samples} messages published")
    if summary := fault_summary(report.faults):
        print(summary)


def fault_summary(faults: Mapping[Fault, int]) -> str | None:
    """Return one line counting the injected faults, or ``None`` without any."""
    if not faults:
        return None
    counts = " ".join(f"{fault.value}={count}" for fault, count in sorted(faults.items()))
    return f"chaos: {counts}"


def _fetch(environment: Environment, http_factory: HttpFactory) -> None:
    print(fetch_dump(http_factory(user_agent()), environment.data_dir))


def openf1_client(user_agent: str) -> OpenF1Client:
    """Build the client that talks to OpenF1."""
    return OpenF1Client(user_agent, sleeper=SystemSleeper(), clock=SystemClock())


def _fetch_telemetry(
    args: argparse.Namespace, environment: Environment, factory: OpenF1Factory
) -> None:
    source = YamlFileSource(environment.config_dir / "replayer.yaml")
    settings = SettingsStore(ReplayerSettings, source).current()
    season = settings.telemetry.season or settings.live_season
    report = fetch_telemetry(
        factory(user_agent()),
        FileRecordingCache(environment.data_dir / OPENF1_CACHE),
        Catalog(CsvDumpReader(dump_dir_for(args, environment))),
        season=season,
        rounds=settings.telemetry.rounds,
    )
    print("\n".join(report.lines()))


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    http_factory: HttpFactory = UrllibHttpClient,
    openf1_factory: OpenF1Factory = openf1_client,
) -> int:
    """Run the replayer's command line.

    Args:
        argv: Arguments after the program name; defaults to ``sys.argv``.
        env: Environment variables; defaults to ``os.environ``.
        http_factory: Builds the HTTP client from a user agent.
        openf1_factory: Builds the OpenF1 client from a user agent.

    Returns:
        The process exit status.

    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    environment = environment_from(os.environ if env is None else env)
    try:
        if args.command == "fetch":
            _fetch(environment, http_factory)
        elif args.command == "fetch-telemetry":
            _fetch_telemetry(args, environment, openf1_factory)
        else:
            with _runtime(args, environment) as runtime:
                if args.command in {"backfill", "run"}:
                    _backfill(runtime)
                if args.command in {"live", "run"}:
                    _live(runtime)
    except _EXPECTED_ERRORS as error:
        print(f"vane-replayer: {error}", file=sys.stderr)
        return 1
    return 0


def run() -> None:
    """Console script entry point."""
    raise SystemExit(main())
