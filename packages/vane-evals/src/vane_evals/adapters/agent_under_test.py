"""Wires the real agent over the frozen snapshot, with the model to be measured."""

import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

import yaml
from langgraph.checkpoint.memory import InMemorySaver

from vane_agent import main as agent_main
from vane_agent.app.deps import AgentDeps
from vane_agent.app.service import AgentService
from vane_agent.app.training import TASKS
from vane_agent.ports.classifiers import Classifiers
from vane_models.app.registry import ProviderRegistry

_SETTINGS_NAME = "analytics-agent.yaml"


@dataclass(frozen=True, slots=True)
class ModelChoice:
    """What to put in place of the configured models; ``None`` keeps them."""

    provider: str | None = None
    model: str | None = None
    embedder: str | None = None


@dataclass(frozen=True, slots=True)
class AgentSetup:
    """Everything the agent is built from.

    Attributes:
        config_dir: Holds ``analytics-agent.yaml`` and ``glossary.yaml``.
        snapshot_dir: The frozen snapshot.
        training_dir: Labelled examples of the classifiers.
        models: Models replacing the configured ones.
        classifiers: Replaces the trained classifiers.

    """

    config_dir: Path
    snapshot_dir: Path
    training_dir: Path
    models: ModelChoice
    classifiers: Classifiers | None = None


@dataclass(frozen=True, slots=True)
class RunningAgent:
    """The agent and what it was configured with."""

    service: AgentService
    model: str
    embedder: str
    classifier_report: Callable[[], str]
    warm_up: Callable[[], None]


@contextmanager
def open_agent(
    setup: AgentSetup, env: Mapping[str, str], registry: ProviderRegistry
) -> Iterator[RunningAgent]:
    """Run the agent exactly as ``vane-agent serve`` builds it, minus the HTTP server.

    The settings are a copy with the chosen models written into it; state
    (trained classifiers, checkpoints) lives in a temporary directory.
    """
    with tempfile.TemporaryDirectory(prefix="vane-eval-agent-") as scratch:
        config = Path(scratch) / "config"
        shutil.copytree(setup.config_dir, config)
        settings = _with_models(config / _SETTINGS_NAME, setup.models)
        variables = dict(env) | {
            "VANE_CONFIG_DIR": str(config),
            "VANE_SNAPSHOT_DIR": str(setup.snapshot_dir),
            "VANE_AGENT_STATE_DIR": str(Path(scratch) / "state"),
            "VANE_AGENT_TRAINING_DIR": str(setup.training_dir),
            "VANE_CONFIG_POLL": "1",
        }
        environment = agent_main.environment_from(variables)
        with agent_main.open_runtime(environment, variables, registry) as runtime:

            def pin() -> AgentDeps:
                deps = runtime.pin()
                if setup.classifiers is None:
                    return deps
                return replace(deps, classifiers=setup.classifiers)

            def classifier_report() -> str:
                embedder = runtime.pin().embedder
                return "\n".join(runtime.classifiers.train(task, embedder) for task in TASKS)

            def warm_up() -> None:
                # Loading a local model takes tens of seconds; it is not the
                # latency of a question.
                AgentService(InMemorySaver(), pin).ask("How many drivers are there?")

            yield RunningAgent(
                AgentService(InMemorySaver(), pin),
                _name(settings["chat"]),
                _name(settings["embedder"]),
                classifier_report,
                warm_up,
            )


def _with_models(path: Path, choice: ModelChoice) -> dict[str, dict[str, object]]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    models = document["models"]
    if choice.provider is not None:
        models["chat"]["provider"] = choice.provider
    if choice.model is not None:
        models["chat"]["model"] = choice.model
    if choice.embedder is not None:
        models["embedder"] = {"provider": choice.embedder, "model": choice.embedder}
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    selected: dict[str, dict[str, object]] = models
    return selected


def _name(section: Mapping[str, object]) -> str:
    return f"{section['provider']}/{section['model']}"
