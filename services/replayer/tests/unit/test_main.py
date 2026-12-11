import hashlib
import io
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest

from vane_replayer import main as cli


def test_environment_defaults() -> None:
    environment = cli.environment_from({})

    assert environment.data_dir == Path("data")
    assert environment.config_dir == Path("config")
    assert environment.pg_dsn is None


def test_environment_reads_the_documented_variables() -> None:
    environment = cli.environment_from(
        {"VANE_DATA_DIR": "/d", "VANE_CONFIG_DIR": "/c", "VANE_PG_DSN": "postgresql://x"}
    )

    assert (environment.data_dir, environment.config_dir) == (Path("/d"), Path("/c"))
    assert environment.pg_dsn == "postgresql://x"


@pytest.mark.parametrize("command", ["fetch", "backfill", "live", "run"])
def test_every_documented_subcommand_parses(command: str) -> None:
    assert cli.build_parser().parse_args([command]).command == command


def test_dump_dir_is_an_option_of_the_loading_commands() -> None:
    args = cli.build_parser().parse_args(["run", "--dump-dir", "/dump"])

    assert args.dump_dir == Path("/dump")


def test_a_command_is_required() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


def test_user_agent_names_the_project_and_version() -> None:
    assert cli.user_agent().startswith("vane/")
    assert len(cli.user_agent()) > len("vane/")


class FakeHttp:
    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent
        FakeHttp.created.append(user_agent)

    created: list[str] = []  # noqa: RUF012 - test spy

    def get_json(self, url: str) -> Mapping[str, object]:
        archive = self._archive()
        return {
            "delayed_dumps": {
                "csv": {
                    "download_url": url + "zip",
                    "file_hash": hashlib.sha256(archive).hexdigest(),
                }
            }
        }

    def download(self, url: str, destination: Path) -> None:
        assert url.endswith("zip")
        destination.write_bytes(self._archive())

    @staticmethod
    def _archive() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("formula_one_round.csv", "id\n")
        return buffer.getvalue()


def test_fetch_downloads_into_the_data_dir_with_the_user_agent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = cli.main(["fetch"], {"VANE_DATA_DIR": str(tmp_path)}, http_factory=FakeHttp)

    assert status == 0
    target = Path(capsys.readouterr().out.strip())
    assert target.parent == tmp_path / "jolpica"
    assert (target / "formula_one_round.csv").exists()
    assert FakeHttp.created[-1] == cli.user_agent()


def test_expected_failures_exit_with_a_message_not_a_traceback(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    status = cli.main(["backfill", "--dump-dir", str(tmp_path)], {})

    assert status == 1
    assert "VANE_PG_DSN" in capsys.readouterr().err


def test_loading_without_a_fetched_dump_says_how_to_get_one(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    status = cli.main(["backfill"], {"VANE_DATA_DIR": str(tmp_path), "VANE_PG_DSN": "x"})

    assert status == 1
    assert "make data" in capsys.readouterr().err


def test_console_entry_point_exits_with_the_command_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "main", lambda: 7)

    with pytest.raises(SystemExit) as raised:
        cli.run()

    assert raised.value.code == 7
