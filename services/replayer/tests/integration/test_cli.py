from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from vane_replayer import main as cli

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"


def environment(tmp_path: Path, dsn: str, config: str) -> dict[str, str]:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "replayer.yaml").write_text(config, encoding="utf-8")
    return {"VANE_PG_DSN": dsn, "VANE_CONFIG_DIR": str(config_dir), "VANE_DATA_DIR": str(tmp_path)}


def count(connection: psycopg.Connection, table: str) -> int:
    query = sql.SQL("select count(*) from {}.{}").format(
        sql.Identifier("f1"), sql.Identifier(table)
    )
    row = connection.execute(query).fetchone()
    assert row is not None
    return int(row[0])


def test_backfill_command_loads_earlier_seasons(
    tmp_path: Path,
    postgres_dsn: str,
    connection: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = environment(tmp_path, postgres_dsn, "live_season: 2025\n")

    status = cli.main(["backfill", "--dump-dir", str(FIXTURE)], env)

    assert status == 0
    assert count(connection, "laps") == 1886
    assert "backfill:" in capsys.readouterr().out


def test_run_command_backfills_then_replays_live(
    tmp_path: Path,
    postgres_dsn: str,
    connection: psycopg.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = environment(tmp_path, postgres_dsn, "live_season: 2024\nspeed: 1000000000\n")

    status = cli.main(["run", "--dump-dir", str(FIXTURE)], env)

    assert status == 0
    assert count(connection, "session_entries") == 130
    out = capsys.readouterr().out
    assert "backfill:" in out
    assert "live: 9 sessions" in out


def test_invalid_settings_exit_cleanly(
    tmp_path: Path, postgres_dsn: str, capsys: pytest.CaptureFixture[str]
) -> None:
    env = environment(tmp_path, postgres_dsn, "speed: fast\n")

    assert cli.main(["live", "--dump-dir", str(FIXTURE)], env) == 1
    assert "vane-replayer:" in capsys.readouterr().err
