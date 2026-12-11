import hashlib
import io
import zipfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import pytest

from vane_replayer import main as cli
from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.adapters.openf1_cache import FileRecordingCache
from vane_replayer.app.catalog import Catalog
from vane_replayer.app.fetch_telemetry import fetch_telemetry
from vane_replayer.domain.chaos import Fault
from vane_replayer.domain.settings import ReplayerSettings, TelemetrySettings
from vane_replayer.ports.openf1 import OpenF1Error
from vane_replayer.testing import WEEKEND_FIXTURE, SyntheticOpenF1


def test_environment_defaults() -> None:
    environment = cli.environment_from({})

    assert environment.data_dir == Path("data")
    assert environment.config_dir == Path("config")
    assert environment.pg_dsn is None
    assert environment.dump_dir is None
    assert environment.poll is False


def test_environment_reads_fixture_mode_polling_and_heartbeat(tmp_path: Path) -> None:
    beat_file = tmp_path / "hb"
    environment = cli.environment_from(
        {
            "VANE_DUMP_DIR": "/fixture",
            "VANE_CONFIG_POLL": "1",
            "VANE_HEARTBEAT_FILE": str(beat_file),
        }
    )

    assert environment.dump_dir == Path("/fixture")
    assert environment.poll is True
    environment.beat()
    assert beat_file.is_file()


def test_environment_reads_the_documented_variables() -> None:
    environment = cli.environment_from(
        {"VANE_DATA_DIR": "/d", "VANE_CONFIG_DIR": "/c", "VANE_PG_DSN": "postgresql://x"}
    )

    assert (environment.data_dir, environment.config_dir) == (Path("/d"), Path("/c"))
    assert environment.pg_dsn == "postgresql://x"


@pytest.mark.parametrize("command", ["fetch", "fetch-telemetry", "backfill", "live", "run"])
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


def test_the_dump_dir_variable_selects_the_source_over_the_fetched_dump(tmp_path: Path) -> None:
    args = cli.build_parser().parse_args(["run"])
    fetched = tmp_path / "data" / "jolpica" / "abc"
    fetched.mkdir(parents=True)
    env = cli.environment_from({"VANE_DATA_DIR": str(tmp_path / "data"), "VANE_DUMP_DIR": "/fx"})

    assert cli.dump_dir_for(args, env) == Path("/fx")


def test_the_option_beats_the_variable_and_the_fetched_dump_is_the_fallback(
    tmp_path: Path,
) -> None:
    fetched = tmp_path / "jolpica" / "abc"
    fetched.mkdir(parents=True)
    plain = cli.environment_from({"VANE_DATA_DIR": str(tmp_path)})
    with_var = cli.environment_from({"VANE_DUMP_DIR": "/fx"})

    option = cli.build_parser().parse_args(["run", "--dump-dir", "/opt"])
    assert cli.dump_dir_for(option, with_var) == Path("/opt")
    assert cli.dump_dir_for(cli.build_parser().parse_args(["run"]), plain) == fetched


def test_injected_faults_are_summarised_by_name() -> None:
    faults = {Fault.NULL_REFERENCE: 3, Fault.LAP_NUMBER: 12}

    assert cli.fault_summary(faults) == "chaos: lap_number=12 null_reference=3"


def test_a_clean_replay_has_no_fault_summary() -> None:
    assert cli.fault_summary({}) is None


def test_fetch_telemetry_downloads_the_configured_rounds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "replayer.yaml").write_text("live_season: 2024\ntelemetry:\n  rounds: [5]\n")
    agents: list[str] = []

    def factory(user_agent: str) -> SyntheticOpenF1:
        agents.append(user_agent)
        return SyntheticOpenF1()

    status = cli.main(
        ["fetch-telemetry", "--dump-dir", str(WEEKEND_FIXTURE)],
        {"VANE_DATA_DIR": str(tmp_path / "data"), "VANE_CONFIG_DIR": str(tmp_path)},
        openf1_factory=factory,
    )

    assert status == 0
    assert agents == [cli.user_agent()]
    assert "fetched rounds: 5" in capsys.readouterr().out
    assert list((tmp_path / "data" / "openf1").glob("*/meta.json"))


def test_a_refused_download_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "replayer.yaml").write_text("telemetry:\n  rounds: [5]\n")

    class Refusing:
        def get(
            self,
            endpoint: str,
            params: Mapping[str, object],
            window: tuple[datetime, datetime] | None = None,
        ) -> list[Mapping[str, object]]:
            del endpoint, params, window
            raise OpenF1Error("OpenF1 refused the request")

    status = cli.main(
        ["fetch-telemetry", "--dump-dir", str(WEEKEND_FIXTURE)],
        {"VANE_DATA_DIR": str(tmp_path / "data"), "VANE_CONFIG_DIR": str(tmp_path)},
        openf1_factory=lambda _: Refusing(),
    )

    assert status == 1
    assert "refused" in capsys.readouterr().err


def test_environment_reads_the_broker() -> None:
    assert cli.environment_from({}).kafka_bootstrap is None
    environment = cli.environment_from({"VANE_KAFKA_BOOTSTRAP": "redpanda:9092"})
    assert environment.kafka_bootstrap == "redpanda:9092"


def _downloaded(data_dir: Path) -> None:
    catalog = Catalog(CsvDumpReader(WEEKEND_FIXTURE))
    cache = FileRecordingCache(data_dir / "openf1")
    fetch_telemetry(SyntheticOpenF1(), cache, catalog, season=2024, rounds=(5,))


def test_downloaded_recordings_are_replayed_to_the_broker(tmp_path: Path) -> None:
    _downloaded(tmp_path)
    environment = cli.environment_from(
        {"VANE_DATA_DIR": str(tmp_path), "VANE_KAFKA_BOOTSTRAP": "127.0.0.1:1"}
    )

    recordings, publisher = cli.telemetry_for(environment, ReplayerSettings())

    assert list(recordings) == ["session_MyYzQgij"]
    assert publisher is not None


@pytest.mark.parametrize(
    ("settings", "downloaded"),
    [
        (ReplayerSettings(telemetry=TelemetrySettings(enabled=False)), True),
        (ReplayerSettings(), False),
    ],
)
def test_without_recordings_nothing_connects_to_the_broker(
    tmp_path: Path, settings: ReplayerSettings, *, downloaded: bool
) -> None:
    if downloaded:
        _downloaded(tmp_path)
    environment = cli.environment_from(
        {"VANE_DATA_DIR": str(tmp_path), "VANE_KAFKA_BOOTSTRAP": "127.0.0.1:1"}
    )

    assert cli.telemetry_for(environment, settings) == ({}, None)


def test_without_a_broker_there_is_no_publisher(tmp_path: Path) -> None:
    _downloaded(tmp_path)
    environment = cli.environment_from({"VANE_DATA_DIR": str(tmp_path)})

    recordings, publisher = cli.telemetry_for(environment, ReplayerSettings())

    assert recordings
    assert publisher is None
