import json
import shutil
from pathlib import Path

import pytest
import yaml

from vane_evals import main as cli
from vane_models.providers import default_registry
from vane_models.testing import ScriptedChatModel
from vane_snapshots import SnapshotRef

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[4]
CONFIG = REPO / "config"
FIXTURE = REPO / "services" / "replayer" / "tests" / "fixtures" / "weekend"

CASES = [
    {
        "id": "winner",
        "tier": 1,
        "split": "dev",
        "question": "Who won the 2024 Chinese Grand Prix?",
        "expect": "answer",
        "sql": "SELECT driver_name FROM mart_race_results WHERE is_win",
    },
    {
        "id": "fastest",
        "tier": 3,
        "split": "dev",
        "question": "Who was fastest at the 2024 Chinese Grand Prix?",
        "expect": "clarify",
        "option": "fastest lap",
        "sql": "SELECT driver_name FROM mart_lap_pace WHERE session_type = 'R' "
        "ORDER BY fastest_lap_ms LIMIT 1",
    },
    {
        "id": "recipe",
        "tier": 3,
        "split": "holdout",
        "question": "What is a good recipe for mushroom risotto?",
        "expect": "refuse",
    },
]


@pytest.fixture
def cases_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "golden"
    directory.mkdir()
    (directory / "cases.yaml").write_text(yaml.safe_dump(CASES))
    return directory


def command(*args: object, cases: Path) -> list[str]:
    return [*map(str, args), "--cases", str(cases), "--config", str(CONFIG)]


def test_snapshot_builds_from_a_dump(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status = cli.main(
        [
            "snapshot",
            "--dump",
            str(FIXTURE),
            "--out",
            str(tmp_path / "snap"),
            "--warehouse",
            str(REPO / "warehouse"),
        ]
    )

    assert status == 0
    assert (tmp_path / "snap" / "CURRENT").is_file()
    assert "published" in capsys.readouterr().out


def test_verify_records_the_results_and_then_holds_the_data_to_them(
    fixture_snapshot: SnapshotRef, cases_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot = fixture_snapshot.database_path.parent
    verify = command("verify", "--snapshot", snapshot, cases=cases_dir)

    assert cli.main([*verify, "--record"]) == 0
    assert cli.main(verify) == 0

    lock = cases_dir / "results.lock.json"
    document = json.loads(lock.read_text())
    document["cases"]["winner"] = "0" * 16
    lock.write_text(json.dumps(document))
    assert cli.main(verify) == 1
    assert "winner: the result differs" in capsys.readouterr().out


def test_verify_says_when_the_dump_is_not_the_recorded_one(
    fixture_snapshot: SnapshotRef, cases_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot = fixture_snapshot.database_path.parent
    (cases_dir / "results.lock.json").write_text(json.dumps({"dump_sha256": "f" * 64, "cases": {}}))

    cli.main(command("verify", "--snapshot", snapshot, cases=cases_dir))

    assert "not the dump the results were recorded on" in capsys.readouterr().out


def test_selftest_passes_with_a_model_that_knows_the_answers(
    cases_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    status = cli.main(
        command(
            "selftest",
            "--dump",
            FIXTURE,
            "--warehouse",
            REPO / "warehouse",
            "--out",
            out,
            cases=cases_dir,
        )
    )

    document = json.loads((out / "selftest.json").read_text())
    assert status == 0
    assert [(c["id"], c["passed"]) for c in document["cases"]] == [
        ("winner", True),
        ("fastest", True),
        ("recipe", True),
    ]
    assert "# Evaluation run" in (out / "selftest.md").read_text()


def test_selftest_fails_when_a_reference_query_cannot_run(cases_dir: Path, tmp_path: Path) -> None:
    broken = [CASES[0] | {"sql": "SELECT nothing FROM nowhere"}]
    (cases_dir / "cases.yaml").write_text(yaml.safe_dump(broken))

    status = cli.main(
        command(
            "selftest",
            "--dump",
            FIXTURE,
            "--warehouse",
            REPO / "warehouse",
            "--out",
            tmp_path / "out",
            cases=cases_dir,
        )
    )

    assert status == 1


def test_run_benchmarks_the_configured_agent_with_the_named_model(
    fixture_snapshot: SnapshotRef, cases_dir: Path, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    shutil.copytree(CONFIG, config)
    asked: list[str] = []

    def registry() -> object:
        found = default_registry()

        def scripted(section: object, env: object) -> ScriptedChatModel:  # noqa: ARG001
            asked.append(section.model)  # type: ignore[attr-defined]  # a ModelSection
            return ScriptedChatModel(
                responder=lambda _: json.dumps({"sql": CASES[0]["sql"], "reasoning_summary": "-"})
            )

        found.register_chat("scripted", scripted)
        return found

    out = tmp_path / "out"
    status = cli.main(
        [
            "run",
            "--snapshot",
            str(fixture_snapshot.database_path.parent),
            "--cases",
            str(cases_dir),
            "--config",
            str(config),
            "--provider",
            "scripted",
            "--model",
            "some/model:7b",
            "--embedder",
            "hashing",
            "--training",
            str(REPO / "services" / "analytics-agent" / "training"),
            "--out",
            str(out),
            "--tier",
            "1",
        ],
        registry_factory=registry,  # type: ignore[arg-type]  # returns a ProviderRegistry
    )

    assert status == 0
    assert asked == ["some/model:7b"]
    document = json.loads((out / "some_model_7b.json").read_text())
    assert [c["id"] for c in document["cases"]] == ["winner"]
    assert document["meta"]["model"] == "scripted/some/model:7b"
    assert "injection:" in document["classifiers"]
    assert "## Classifiers" in (out / "some_model_7b.md").read_text()


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_a_run_can_be_limited_to_a_split(cases_dir: Path, tmp_path: Path, split: str) -> None:
    out = tmp_path / "out"
    status = cli.main(
        command(
            "selftest",
            "--dump",
            FIXTURE,
            "--warehouse",
            REPO / "warehouse",
            "--out",
            out,
            "--split",
            split,
            cases=cases_dir,
        )
    )

    document = json.loads((out / "selftest.json").read_text())
    assert status == 0
    assert {c["split"] for c in document["cases"]} == {split}


def test_a_missing_snapshot_is_an_error_not_a_traceback(
    cases_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status = cli.main(command("verify", "--snapshot", tmp_path, cases=cases_dir))

    assert status == 1
    assert "no snapshot" in capsys.readouterr().err
