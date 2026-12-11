import json
import socket
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vane_models.adapters.isolation_forest import IsolationForestDetector
from vane_models.adapters.robust_zscore import RobustZScoreDetector
from vane_runner import main as cli
from vane_runner.adapters.s3_dlq import S3DlqCounter
from vane_runner.app.cycle import CyclePorts
from vane_runner.domain.build import BuildResult
from vane_runner.domain.health import Attempt, AttemptStatus, Health, Success
from vane_runner.domain.settings import RunnerSettings
from vane_runner.testing import (
    FakeClock,
    FixedDlq,
    MemoryHealthStore,
    RecordingPublisher,
    ScriptedTransformer,
    SequenceRunIds,
)


def test_environment_defaults() -> None:
    environment = cli.environment_from({})

    assert environment.snapshot_dir == Path("var/snapshots")
    assert environment.config_dir == Path("config")
    assert environment.dbt_project_dir == Path("warehouse")
    assert environment.dbt_profiles_dir == Path("warehouse")
    assert environment.s3 is None


def test_environment_reads_polling_and_the_heartbeat_file(tmp_path: Path) -> None:
    assert cli.environment_from({}).poll is False

    beat_file = tmp_path / "hb"
    environment = cli.environment_from(
        {"VANE_CONFIG_POLL": "1", "VANE_HEARTBEAT_FILE": str(beat_file)}
    )

    assert environment.poll is True
    environment.beat()
    assert beat_file.is_file()


def test_environment_reads_the_documented_variables() -> None:
    environment = cli.environment_from(
        {
            "VANE_SNAPSHOT_DIR": "/s",
            "VANE_CONFIG_DIR": "/c",
            "VANE_DBT_PROJECT_DIR": "/p",
            "VANE_DBT_PROFILES_DIR": "/pr",
            "VANE_S3_ENDPOINT": "http://s3:9000",
            "VANE_S3_ACCESS_KEY": "key",
            "VANE_S3_SECRET_KEY": "secret",
            "VANE_S3_BUCKET": "lake",
        }
    )

    assert environment.snapshot_dir == Path("/s")
    assert environment.config_dir == Path("/c")
    assert environment.dbt_project_dir == Path("/p")
    assert environment.dbt_profiles_dir == Path("/pr")
    assert environment.s3 == cli.S3Config("http://s3:9000", "key", "secret", "lake")


def test_profiles_default_to_the_project_directory() -> None:
    environment = cli.environment_from({"VANE_DBT_PROJECT_DIR": "/p"})

    assert environment.dbt_profiles_dir == Path("/p")


def test_the_bucket_defaults_to_bronze() -> None:
    environment = cli.environment_from({"VANE_S3_ENDPOINT": "http://s3:9000"})

    assert environment.s3 == cli.S3Config("http://s3:9000", None, None, "bronze")


@pytest.mark.parametrize("command", ["once", "run"])
def test_every_documented_subcommand_parses(command: str) -> None:
    assert cli.build_parser().parse_args([command]).command == command


def test_a_command_is_required() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


def write_config(directory: Path, text: str = "keep_snapshots: 3\n") -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "pipeline-runner.yaml").write_text(text)


class Factory:
    def __init__(self, transformer: ScriptedTransformer) -> None:
        self.transformer = transformer
        self.publisher = RecordingPublisher()
        self.health = MemoryHealthStore()
        self.settings: list[RunnerSettings] = []

    def __call__(self, _environment: cli.Environment, settings: RunnerSettings) -> CyclePorts:
        self.settings.append(settings)
        return CyclePorts(
            self.transformer,
            self.publisher,
            self.health,
            FixedDlq(),
            FakeClock(),
            SequenceRunIds(),
        )


def env_for(tmp_path: Path) -> Mapping[str, str]:
    return {"VANE_CONFIG_DIR": str(tmp_path / "config"), "VANE_SNAPSHOT_DIR": str(tmp_path / "s")}


def test_once_publishes_and_exits_zero_on_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_config(tmp_path / "config")
    factory = Factory(ScriptedTransformer(BuildResult(success=True, row_counts={"a": 1, "b": 2})))

    status = cli.main(["once"], env_for(tmp_path), ports_factory=factory)

    assert status == 0
    assert factory.publisher.pruned == [3]
    assert "success" in capsys.readouterr().out


def test_once_exits_nonzero_when_the_cycle_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_config(tmp_path / "config")
    factory = Factory(ScriptedTransformer(BuildResult(success=False, error="test t failed")))

    status = cli.main(["once"], env_for(tmp_path), ports_factory=factory)

    assert status == 1
    assert factory.publisher.published == []
    assert "test t failed" in capsys.readouterr().err


def test_a_missing_config_file_is_a_clean_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    factory = Factory(ScriptedTransformer())

    status = cli.main(["once"], env_for(tmp_path), ports_factory=factory)

    assert status == 1
    assert "vane-runner:" in capsys.readouterr().err
    assert factory.settings == []


def test_an_invalid_config_file_is_a_clean_failure(tmp_path: Path) -> None:
    write_config(tmp_path / "config", "keep_snapshots: 0\n")

    assert cli.main(["once"], env_for(tmp_path), ports_factory=Factory(ScriptedTransformer())) == 1


def test_the_adapters_receive_the_start_up_settings(tmp_path: Path) -> None:
    write_config(tmp_path / "config", json.dumps({"gold_schema": "analytics"}))
    factory = Factory(ScriptedTransformer())

    cli.main(["once"], env_for(tmp_path), ports_factory=factory)

    assert factory.settings[0].gold_schema == "analytics"


def test_ports_use_the_object_store_for_dead_letters_when_it_is_configured(tmp_path: Path) -> None:
    environment = cli.environment_from(
        {
            "VANE_SNAPSHOT_DIR": str(tmp_path),
            "VANE_S3_ENDPOINT": "http://127.0.0.1:1",
            "VANE_S3_ACCESS_KEY": "key",
            "VANE_S3_SECRET_KEY": "secret",
        }
    )

    ports = cli.build_ports(environment, RunnerSettings())

    assert isinstance(ports.dlq, S3DlqCounter)


def test_ports_report_no_dead_letters_without_an_object_store(tmp_path: Path) -> None:
    environment = cli.environment_from({"VANE_SNAPSHOT_DIR": str(tmp_path)})

    ports = cli.build_ports(environment, RunnerSettings())

    assert ports.dlq.counts() == {}


def test_the_console_script_exits_with_the_status_of_main(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "main", lambda: 3)

    with pytest.raises(SystemExit) as exit_info:
        cli.run()

    assert exit_info.value.code == 3


def test_run_serves_metrics_seeded_from_the_last_published_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pipeline-runner.yaml").write_text("interval_seconds: 1\n")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    published_at = datetime(2026, 1, 1, tzinfo=UTC)
    health = MemoryHealthStore(
        Health(
            Attempt("old", AttemptStatus.SUCCESS, published_at, None),
            Success("old", published_at),
            {},
            {},
        )
    )
    scraped: list[str] = []

    class Scraping:
        def __init__(self, ports: CyclePorts, *_: object) -> None:
            pass

        def run(self) -> int:
            url = f"http://127.0.0.1:{port}/metrics"
            with urllib.request.urlopen(url, timeout=5) as response:
                scraped.append(response.read().decode())
            return 0

    def factory(_environment: cli.Environment, _settings: RunnerSettings) -> CyclePorts:
        return CyclePorts(
            ScriptedTransformer(),
            RecordingPublisher(),
            health,
            FixedDlq(),
            FakeClock(),
            SequenceRunIds(),
        )

    monkeypatch.setattr(cli, "RunLoop", Scraping)
    env = {"VANE_CONFIG_DIR": str(tmp_path), "VANE_METRICS_PORT": str(port)}

    assert cli.main(["run"], env, ports_factory=factory) == 0
    age = next(
        line for line in scraped[0].splitlines() if line.startswith("vane_runner_snapshot_age")
    )
    assert float(age.split()[1]) > 86_400


def build(tmp_path: Path, **sections: object) -> CyclePorts:
    environment = cli.environment_from({"VANE_SNAPSHOT_DIR": str(tmp_path)})
    return cli.build_ports(environment, RunnerSettings.model_validate(sections))


def test_the_detectors_are_the_ones_the_registry_provides_by_default(tmp_path: Path) -> None:
    scoring = build(tmp_path).scoring

    assert scoring is not None
    assert isinstance(scoring.dlq_detector, RobustZScoreDetector)
    assert isinstance(scoring.lap_detector(), IsolationForestDetector)
    assert scoring.lap_detector() is not scoring.lap_detector()


def test_the_configuration_chooses_the_detectors(tmp_path: Path) -> None:
    scoring = build(
        tmp_path,
        detectors={
            "dlq_rate": {"provider": "isolation_forest"},
            "laps": {"provider": "robust_zscore", "options": {"threshold": 9.0}},
        },
    ).scoring

    assert scoring is not None
    assert isinstance(scoring.dlq_detector, IsolationForestDetector)
    assert isinstance(scoring.lap_detector(), RobustZScoreDetector)


@pytest.mark.parametrize("use", ["dlq_rate", "laps"])
def test_an_unknown_detector_stops_the_runner_at_start_up(tmp_path: Path, use: str) -> None:
    with pytest.raises(ValueError, match="unknown anomaly provider 'nope'"):
        build(tmp_path, detectors={use: {"provider": "nope"}})
