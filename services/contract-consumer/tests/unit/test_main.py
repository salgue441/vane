import socket
import threading
import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest

from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_consumer import main as entry
from vane_consumer.app.dlq_replay import ReplayReport
from vane_consumer.app.ingest import IngestService
from vane_consumer.domain.settings import ConsumerSettings
from vane_consumer.main import (
    MissingEnvironmentError,
    ServiceEnvironment,
    build_service,
    main,
    read_environment,
)

ENV = {
    "VANE_KAFKA_BOOTSTRAP": "127.0.0.1:1",
    "VANE_S3_ENDPOINT": "http://127.0.0.1:1",
    "VANE_S3_ACCESS_KEY": "access",
    "VANE_S3_SECRET_KEY": "secret",
}


def test_the_environment_is_read_with_the_default_bucket() -> None:
    assert read_environment(ENV) == ServiceEnvironment(
        kafka_bootstrap="127.0.0.1:1",
        s3_endpoint="http://127.0.0.1:1",
        s3_access_key="access",
        s3_secret_key="secret",  # noqa: S106  (test credential)
        s3_bucket="bronze",
    )


def test_the_bucket_can_be_overridden() -> None:
    assert read_environment({**ENV, "VANE_S3_BUCKET": "other"}).s3_bucket == "other"


@pytest.mark.parametrize("name", sorted(ENV))
def test_a_missing_variable_is_named_in_the_error(name: str) -> None:
    env = {k: v for k, v in ENV.items() if k != name}
    with pytest.raises(MissingEnvironmentError, match=name):
        read_environment(env)


def test_build_service_wires_the_ingest_service_without_connecting() -> None:
    store = SettingsStore(ConsumerSettings, StubSource({}))
    service = build_service(read_environment(ENV), store)
    assert isinstance(service, IngestService)
    service.shutdown()


def test_main_reports_a_missing_environment_variable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    assert main([]) == 2
    assert "VANE_KAFKA_BOOTSTRAP" in capsys.readouterr().err


def test_serve_polls_and_beats_as_the_environment_asks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "contract-consumer.yaml"
    config.write_text("max_rows: 10\n")
    seen: dict[str, object] = {}

    def watching(_store: object, _path: Path, *, poll: bool) -> object:
        seen["poll"] = poll
        return type("W", (), {"stop": lambda _self: None})()

    def running(_service: object, _stop: object, beat: Callable[[], None]) -> int:
        beat()
        return 0

    monkeypatch.setattr(entry, "start_watching", watching)
    monkeypatch.setattr(entry, "build_service", lambda *_: object())
    monkeypatch.setattr(entry, "run", running)
    beat_file = tmp_path / "hb"
    env = {**ENV, "VANE_CONFIG_POLL": "1", "VANE_HEARTBEAT_FILE": str(beat_file)}

    assert entry.serve(read_environment(env), tmp_path, threading.Event(), env) == 0
    assert seen == {"poll": True}
    assert beat_file.is_file()


def test_dlq_replay_reports_what_it_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    seen: list[tuple[str, ...]] = []

    def replaying(_env: ServiceEnvironment, drop: tuple[str, ...]) -> ReplayReport:
        seen.append(drop)
        return ReplayReport(2, {"pit_stops": 2})

    monkeypatch.setattr(entry, "replay_dead_letters", replaying)

    assert main(["dlq-replay", "--drop-column", "pit_stops.chaos_drift"]) == 0
    assert seen == [("pit_stops.chaos_drift",)]
    assert "landed: pit_stops=2" in capsys.readouterr().out


def test_dlq_replay_refuses_a_bad_column(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)

    assert main(["dlq-replay", "--drop-column", "laps.lap_number"]) == 2
    assert "part of the contract" in capsys.readouterr().err


def test_serve_exposes_metrics_on_the_configured_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "contract-consumer.yaml").write_text("max_rows: 10\n")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    scraped: list[str] = []

    def running(_service: object, _stop: object, _beat: Callable[[], None]) -> int:
        url = f"http://127.0.0.1:{port}/metrics"
        with urllib.request.urlopen(url, timeout=5) as response:
            scraped.append(response.read().decode())
        return 0

    monkeypatch.setattr(entry, "build_service", lambda *_: object())
    monkeypatch.setattr(entry, "run", running)
    env = {**ENV, "VANE_METRICS_PORT": str(port)}

    assert entry.serve(read_environment(env), tmp_path, threading.Event(), env) == 0
    assert "vane_consumer_flush_seconds" in scraped[0]
