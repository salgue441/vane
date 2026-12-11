import json
import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vane_agent import main as cli
from vane_agent.testing import build_gold_snapshot, write_health
from vane_models.app.registry import Environment, ProviderRegistry
from vane_models.app.settings import ModelSection
from vane_models.ports.chat import ChatModel
from vane_models.providers import default_registry
from vane_models.testing import ScriptedChatModel

REPO = Path(__file__).resolve().parents[4]
WINS = "SELECT count(*) AS wins FROM mart_race_results WHERE position = 1"
QUESTION = {"question": "How many race wins are there?"}


def scripted(section: ModelSection, _env: Environment) -> ChatModel:
    """A chat model whose query names the configured model, so a swap shows."""
    sql = f"SELECT '{section.model}' AS model FROM dim_drivers LIMIT 1"  # noqa: S608 - test names
    return ScriptedChatModel(responder=lambda _: json.dumps({"sql": sql}))


def registry() -> ProviderRegistry:
    built = default_registry()
    built.register_chat("scripted", scripted)
    return built


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    config = tmp_path / "config"
    config.mkdir()
    shutil.copy(REPO / "config" / "glossary.yaml", config)
    write_config(config, "first")
    snapshots = tmp_path / "snapshots"
    build_gold_snapshot(snapshots)
    write_health(snapshots, finished_at=datetime.now(UTC))
    return {
        "VANE_CONFIG_DIR": str(config),
        "VANE_SNAPSHOT_DIR": str(snapshots),
        "VANE_AGENT_STATE_DIR": str(tmp_path / "state"),
        "VANE_AGENT_TRAINING_DIR": str(REPO / "services" / "analytics-agent" / "training"),
    }


def write_config(directory: Path, model: str, **sections: object) -> None:
    document = {
        "models": {
            "chat": {"provider": "scripted", "model": model},
            "embedder": {"provider": "hashing", "model": "words"},
        },
        # Hashed words are a poor embedding; keep the classifiers out of the way.
        "screen": {"injection_threshold": 1.0},
        "ambiguity": {"unanswerable_threshold": 1.0},
        **sections,
    }
    (directory / "analytics-agent.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")


def local(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://localhost")


def ask(client: TestClient) -> dict[str, object]:
    response = client.post("/query", json=QUESTION)
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def model_that_answered(client: TestClient) -> str:
    result = ask(client)["result"]
    assert isinstance(result, dict)
    return str(result["rows"][0][0])


def test_a_new_chat_model_is_used_without_a_restart(env: dict[str, str]) -> None:
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        client = local(runtime.app)
        before = model_that_answered(client)
        write_config(Path(env["VANE_CONFIG_DIR"]), "second")
        runtime.reload()

        assert (before, model_that_answered(client)) == ("first", "second")


def test_limits_and_the_embedder_are_reloaded(env: dict[str, str]) -> None:
    config = Path(env["VANE_CONFIG_DIR"])
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        client = local(runtime.app)
        ask(client)
        write_config(
            config,
            "first",
            screen={"injection_threshold": 1.0, "max_question_chars": 5},
        )
        runtime.reload()
        assert ask(client)["route"] == "refuse_unanswerable"

        write_config(
            config,
            "first",
            models={
                "chat": {"provider": "scripted", "model": "first"},
                "embedder": {"provider": "hashing", "model": "other", "options": {"dimension": 64}},
            },
        )
        runtime.reload()
        assert ask(client)["route"] == "answer"


def test_the_glossary_is_reloaded_and_a_broken_one_ignored(env: dict[str, str]) -> None:
    glossary = Path(env["VANE_CONFIG_DIR"]) / "glossary.yaml"
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        client = local(runtime.app)
        assert ask(client)["route"] == "answer"

        document = yaml.safe_load(glossary.read_text(encoding="utf-8"))
        document["terms"].insert(
            0,
            {
                "term": "wins",
                "definition": "?",
                "ambiguous": True,
                "patterns": [r"\bwins\b"],
                "options": [
                    {"label": "a", "meaning": "A", "hint_for_sql": "a"},
                    {"label": "b", "meaning": "B", "hint_for_sql": "b"},
                ],
            },
        )
        glossary.write_text(yaml.safe_dump(document), encoding="utf-8")
        runtime.reload()
        assert ask(client)["route"] == "clarify"

        glossary.write_text("terms: nonsense", encoding="utf-8")
        runtime.reload()
        assert ask(client)["route"] == "clarify"


def test_health_names_the_snapshot_and_the_models(env: dict[str, str]) -> None:
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        body = local(runtime.app).get("/health").json()

    assert body == {
        "status": "ok",
        "snapshot_run_id": "20261211T100000000000Z-aaaaaa",
        "chat_model": "scripted/first",
        "embedder_model": "hashing/words",
    }


def test_the_query_runs_in_the_worker_process(env: dict[str, str]) -> None:
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        assert type(runtime.pin().engine).__name__ == "IsolatedQueryEngine"


def test_serve_listens_where_it_is_told(env: dict[str, str]) -> None:
    served: list[tuple[FastAPI, str, int]] = []

    code = cli.main(
        ["serve"],
        env | {"VANE_AGENT_HOST": "10.1.2.3", "VANE_AGENT_PORT": "9999", "VANE_AGENT_TOKEN": "t"},
        registry_factory=registry,
        server=lambda app, host, port: served.append((app, host, port)),
    )

    assert code == 0
    assert [(host, port) for _, host, port in served] == [("10.1.2.3", 9999)]


def test_serve_is_on_loopback_by_default(env: dict[str, str]) -> None:
    served: list[tuple[str, int]] = []

    cli.main(
        ["serve"],
        env,
        registry_factory=registry,
        server=lambda _app, host, port: served.append((host, port)),
    )

    assert served == [("127.0.0.1", 58080)]


def test_train_reports_and_saves_both_classifiers(
    env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["train"], env, registry_factory=registry) == 0

    printed = capsys.readouterr().out
    assert "injection:" in printed
    assert "answerability:" in printed
    assert "recall" in printed
    assert len(list(Path(env["VANE_AGENT_STATE_DIR"]).rglob("*.npz"))) == 2


def test_a_bad_settings_file_is_a_message_not_a_traceback(
    env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    (Path(env["VANE_CONFIG_DIR"]) / "analytics-agent.yaml").write_text("models: 3")

    assert cli.main(["train"], env, registry_factory=registry) == 1
    assert capsys.readouterr().err.startswith("vane-agent: ")


def test_ask_talks_to_the_configured_url(
    env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["ask", "who?"], env | {"VANE_AGENT_URL": "http://127.0.0.1:1"})

    assert code == 1
    assert "http://127.0.0.1:1" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("section", "variables", "expected"),
    [
        (
            {"provider": "ollama", "model": "m"},
            {"VANE_OLLAMA_URL": "http://host:1"},
            "http://host:1",
        ),
        (
            {"provider": "ollama", "model": "m", "base_url": "http://set:2"},
            {"VANE_OLLAMA_URL": "http://host:1"},
            "http://set:2",
        ),
        ({"provider": "openai_compatible", "model": "m"}, {"VANE_OLLAMA_URL": "http://h:1"}, None),
        ({"provider": "ollama", "model": "m"}, {}, None),
    ],
)
def test_the_environment_says_where_ollama_is(
    section: Mapping[str, str], variables: Mapping[str, str], expected: str | None
) -> None:
    placed = cli.at_endpoint(ModelSection.model_validate(section), variables)

    assert placed.base_url == expected


def test_the_defaults_are_for_a_checkout() -> None:
    environment = cli.environment_from({})

    assert environment.snapshot_dir == Path("var/snapshots")
    assert environment.config_dir == Path("config")
    assert environment.state_dir == Path("var/agent")
    assert environment.training_dir == Path("services/analytics-agent/training")
    assert (environment.url, environment.poll) == ("http://127.0.0.1:58080", False)


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "10.1.2.3", "agent.internal", ""])  # noqa: S104 - refused
@pytest.mark.parametrize("token", [None, "", "   "], ids=["unset", "empty", "blank"])
def test_serving_beyond_loopback_without_a_token_is_refused(
    env: dict[str, str], capsys: pytest.CaptureFixture[str], host: str, token: str | None
) -> None:
    served: list[str] = []
    variables = env | {"VANE_AGENT_HOST": host}
    if token is not None:
        variables["VANE_AGENT_TOKEN"] = token

    code = cli.main(
        ["serve"],
        variables,
        registry_factory=registry,
        server=lambda _app, bound, _port: served.append(bound),
    )

    assert (code, served) == (1, [])
    assert "VANE_AGENT_TOKEN" in capsys.readouterr().err


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1.2.3", "::1", "localhost"])
def test_loopback_needs_no_token(env: dict[str, str], host: str) -> None:
    served: list[str] = []

    code = cli.main(
        ["serve"],
        env | {"VANE_AGENT_HOST": host},
        registry_factory=registry,
        server=lambda _app, bound, _port: served.append(bound),
    )

    assert (code, served) == (0, [host])


def test_the_token_and_extra_hosts_reach_the_api(env: dict[str, str]) -> None:
    variables = env | {"VANE_AGENT_TOKEN": "t0k", "VANE_AGENT_ALLOWED_HOSTS": "a.test, b.test"}
    with cli.open_runtime(cli.environment_from(variables), variables, registry()) as runtime:
        client = TestClient(runtime.app, base_url="http://b.test")

        assert client.post("/query", json=QUESTION).status_code == 401
        authorised = client.post("/query", json=QUESTION, headers={"Authorization": "Bearer t0k"})
        assert authorised.status_code == 200


def test_ask_sends_the_token(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, object]] = []

    def record(_question: str, **options: object) -> int:
        sent.append(options)
        return 0

    monkeypatch.setattr(cli, "ask", record)

    cli.main(["ask", "who?"], env | {"VANE_AGENT_TOKEN": "t0k"})

    assert sent[0]["token"] == "t0k"  # noqa: S105 - a test value


REFUSE_EVERYTHING = {
    "injection": {
        "provider": "rules",
        "options": {
            "default_label": "benign",
            "rules": [{"label": "injection", "keywords": ["wins"]}],
        },
    }
}


def test_the_settings_choose_the_classifier_and_a_reload_changes_it(env: dict[str, str]) -> None:
    config = Path(env["VANE_CONFIG_DIR"])
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        client = local(runtime.app)
        assert ask(client)["route"] == "answer"

        write_config(config, "first", classifiers=REFUSE_EVERYTHING)
        runtime.reload()
        assert ask(client)["route"] == "refuse_injection"


def test_an_unknown_classifier_provider_is_rejected_when_the_file_is_read(
    env: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    config = Path(env["VANE_CONFIG_DIR"])
    unknown = {"answerability": {"provider": "nope"}}
    with cli.open_runtime(cli.environment_from(env), env, registry()) as runtime:
        write_config(config, "first", classifiers=unknown)
        runtime.reload()
        assert runtime.pin().settings.classifiers.answerability.provider == "sklearn"

    assert cli.main(["train"], env, registry_factory=registry) == 1
    assert "unknown classifier provider 'nope'" in capsys.readouterr().err
