"""Composition root and command line of the replayer.

This is the only module that builds concrete adapters.
"""

import argparse
import os
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import psycopg

from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.errors import InvalidSettingsError
from vane_config.domain.store import SettingsStore
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.http_client import UrllibHttpClient
from vane_replayer.adapters.postgres_progress import PostgresProgressStore
from vane_replayer.adapters.postgres_store import PostgresStore
from vane_replayer.adapters.system_time import SystemClock, SystemSleeper
from vane_replayer.app.backfill import Backfill
from vane_replayer.app.fetch import ChecksumMismatchError, fetch_dump, latest_dump_dir
from vane_replayer.app.live import LiveReplay
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.ports.http import HttpClient

type HttpFactory = Callable[[str], HttpClient]

_EXPECTED_ERRORS = (
    OSError,
    ValueError,
    LookupError,
    ChecksumMismatchError,
    InvalidSettingsError,
    psycopg.Error,
)


@dataclass(frozen=True, slots=True)
class Environment:
    """Process configuration taken from environment variables."""

    data_dir: Path
    config_dir: Path
    pg_dsn: str | None


def environment_from(env: Mapping[str, str]) -> Environment:
    """Read ``VANE_DATA_DIR``, ``VANE_CONFIG_DIR`` and ``VANE_PG_DSN``."""
    return Environment(
        data_dir=Path(env.get("VANE_DATA_DIR", "data")),
        config_dir=Path(env.get("VANE_CONFIG_DIR", "config")),
        pg_dsn=env.get("VANE_PG_DSN"),
    )


def user_agent() -> str:
    """Return ``vane/<version>``, sent with every download request."""
    return f"vane/{version('vane-replayer')}"


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(prog="vane-replayer", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="download the Jolpica CSV dump into VANE_DATA_DIR")
    helps = {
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


@contextmanager
def _runtime(args: argparse.Namespace, environment: Environment) -> Iterator[Runtime]:
    dump_dir = args.dump_dir or latest_dump_dir(environment.data_dir)
    if not environment.pg_dsn:
        raise ValueError("VANE_PG_DSN is not set")
    config_path = environment.config_dir / "replayer.yaml"
    settings = SettingsStore(ReplayerSettings, YamlFileSource(config_path))
    watcher = start_watching(settings, config_path)
    restore_sighup = install_sighup(settings)
    try:
        with psycopg.connect(environment.pg_dsn, autocommit=True) as connection:
            yield Runtime(
                CsvDumpReader(dump_dir),
                PostgresStore(connection),
                PostgresProgressStore(connection),
                settings,
            )
    finally:
        restore_sighup()
        watcher.stop()


def _backfill(runtime: Runtime) -> None:
    report = Backfill(runtime.reader, runtime.store, runtime.settings, SystemClock()).run()
    rows = sum(report.rows.values())
    print(f"backfill: {rows} rows in {report.elapsed_seconds:.1f}s")


def _live(runtime: Runtime) -> None:
    report = LiveReplay(
        reader=runtime.reader,
        store=runtime.store,
        progress=runtime.progress,
        settings=runtime.settings,
        sleeper=SystemSleeper(),
        clock=SystemClock(),
    ).run()
    print(
        f"live: {report.sessions} sessions, {report.events} events in {report.elapsed_seconds:.1f}s"
    )


def _fetch(environment: Environment, http_factory: HttpFactory) -> None:
    print(fetch_dump(http_factory(user_agent()), environment.data_dir))


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    http_factory: HttpFactory = UrllibHttpClient,
) -> int:
    """Run the replayer's command line.

    Args:
        argv: Arguments after the program name; defaults to ``sys.argv``.
        env: Environment variables; defaults to ``os.environ``.
        http_factory: Builds the HTTP client from a user agent.

    Returns:
        The process exit status.

    """
    args = build_parser().parse_args(argv)
    environment = environment_from(os.environ if env is None else env)
    try:
        if args.command == "fetch":
            _fetch(environment, http_factory)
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
