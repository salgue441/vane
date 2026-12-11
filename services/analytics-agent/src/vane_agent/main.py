"""Composition root and command line of the analytics agent.

This is the only module that builds concrete adapters.
"""

import argparse
import ipaddress
import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

import uvicorn
from fastapi import FastAPI
from pydantic import model_validator

from vane_agent.adapters.checkpoints import open_checkpointer
from vane_agent.adapters.cli_client import ask
from vane_agent.adapters.http_api import RequestIdFilter, create_app
from vane_agent.adapters.isolated_engine import IsolatedQueryEngine, IsolationLimits
from vane_agent.adapters.snapshot_directory import DirectorySnapshots
from vane_agent.adapters.trained_classifiers import NamedEmbedder, TrainedClassifiers
from vane_agent.app.deps import AgentDeps
from vane_agent.app.service import AgentService
from vane_agent.app.settings import AgentSettings
from vane_agent.app.training import TASKS
from vane_agent.domain.glossary import Glossary
from vane_agent.domain.retrieval import SchemaIndexCache
from vane_config.adapters.process import polling_from
from vane_config.adapters.signals import install_sighup
from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.errors import InvalidSettingsError
from vane_config.domain.store import SettingsStore
from vane_models.app.build import build_chat_model, build_embedder
from vane_models.app.registry import ProviderRegistry
from vane_models.app.settings import ModelSection, ModelsSettings
from vane_models.app.swap import (
    SwappableChatModel,
    SwappableEmbedder,
    bind_chat_to_store,
    bind_embedder_to_store,
)
from vane_models.domain.errors import ModelError
from vane_models.ports.chat import ChatModel
from vane_models.providers import default_registry

logger = logging.getLogger(__name__)

_SETTINGS_NAME = "analytics-agent.yaml"
_GLOSSARY_NAME = "glossary.yaml"
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 58080
_EXPECTED_ERRORS = (OSError, ValueError, InvalidSettingsError, ModelError)
_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s"

type Server = Callable[[FastAPI, str, int], None]


@dataclass(frozen=True, slots=True)
class ProcessEnvironment:
    """Process configuration taken from environment variables."""

    snapshot_dir: Path
    config_dir: Path
    state_dir: Path
    training_dir: Path
    host: str
    port: int
    url: str
    token: str | None
    extra_hosts: tuple[str, ...]
    poll: bool


def environment_from(env: Mapping[str, str]) -> ProcessEnvironment:
    """Read the ``VANE_*`` variables the agent uses.

    ``VANE_SNAPSHOT_DIR`` (``var/snapshots``), ``VANE_CONFIG_DIR``
    (``config``), ``VANE_AGENT_STATE_DIR`` (``var/agent``: checkpoints and
    trained classifiers), ``VANE_AGENT_TRAINING_DIR`` (the labelled
    examples), ``VANE_AGENT_HOST`` and ``VANE_AGENT_PORT`` (where ``serve``
    listens), ``VANE_AGENT_URL`` (where ``ask`` connects),
    ``VANE_AGENT_TOKEN`` (bearer token the API requires and ``ask`` sends),
    ``VANE_AGENT_ALLOWED_HOSTS`` (more ``Host`` names to serve, comma
    separated) and ``VANE_CONFIG_POLL``. ``VANE_OLLAMA_URL`` and API keys are read by the
    model providers.
    """
    port = int(env.get("VANE_AGENT_PORT") or _DEFAULT_PORT)
    return ProcessEnvironment(
        snapshot_dir=Path(env.get("VANE_SNAPSHOT_DIR", "var/snapshots")),
        config_dir=Path(env.get("VANE_CONFIG_DIR", "config")),
        state_dir=Path(env.get("VANE_AGENT_STATE_DIR", "var/agent")),
        training_dir=Path(env.get("VANE_AGENT_TRAINING_DIR", "services/analytics-agent/training")),
        host=env.get("VANE_AGENT_HOST", _DEFAULT_HOST),
        port=port,
        url=env.get("VANE_AGENT_URL") or f"http://{_DEFAULT_HOST}:{port}",
        token=env.get("VANE_AGENT_TOKEN", "").strip() or None,
        extra_hosts=tuple(
            name
            for name in map(str.strip, env.get("VANE_AGENT_ALLOWED_HOSTS", "").split(","))
            if name
        ),
        poll=polling_from(env),
    )


def at_endpoint(section: ModelSection, env: Mapping[str, str]) -> ModelSection:
    """Point an Ollama model with no ``base_url`` at ``VANE_OLLAMA_URL``."""
    url = env.get("VANE_OLLAMA_URL")
    if not url or section.provider != "ollama" or section.base_url:
        return section
    return section.model_copy(update={"base_url": url})


class _Models:
    """Builds the chat model and the embedder from a ``models`` section."""

    def __init__(self, registry: ProviderRegistry, env: Mapping[str, str]) -> None:
        self._registry = registry
        self._env = env

    def chat(self, models: ModelsSettings) -> ChatModel:
        placed = models.model_copy(update={"chat": at_endpoint(models.chat, self._env)})
        return build_chat_model(placed, self._registry, self._env)

    def embedder(self, models: ModelsSettings) -> NamedEmbedder:
        placed = models.model_copy(update={"embedder": at_endpoint(models.embedder, self._env)})
        inner = build_embedder(placed, self._registry, self._env)
        return NamedEmbedder(inner, f"{models.embedder.provider}/{models.embedder.model}")


@dataclass(frozen=True)
class Runtime:
    """A wired agent.

    Attributes:
        app: The HTTP application.
        pin: The dependencies a question starting now would get.
        reload: Re-reads the settings and the glossary.
        classifiers: The trained classifiers.

    """

    app: FastAPI
    pin: Callable[[], AgentDeps]
    reload: Callable[[], None]
    classifiers: TrainedClassifiers


class _Both:
    """Reloads the settings and the glossary together, for SIGHUP."""

    def __init__(
        self, settings: SettingsStore[AgentSettings], glossary: SettingsStore[Glossary]
    ) -> None:
        self._stores = (settings, glossary)

    def reload(self) -> None:
        for store in self._stores:
            store.reload()


def _checked_against(registry: ProviderRegistry) -> type[AgentSettings]:
    """Return settings that refuse a classifier provider the registry does not have."""

    class RegisteredAgentSettings(AgentSettings):
        @model_validator(mode="after")
        def _classifiers_are_registered(self) -> Self:
            known = registry.classifier_names()
            for section in self.classifiers.by_task().values():
                if section.provider not in known:
                    raise ValueError(
                        f"unknown classifier provider {section.provider!r}; registered: {known}"
                    )
            return self

    return RegisteredAgentSettings


def _settings_store(
    environment: ProcessEnvironment, registry: ProviderRegistry
) -> SettingsStore[AgentSettings]:
    path = environment.config_dir / _SETTINGS_NAME
    return SettingsStore(_checked_against(registry), YamlFileSource(path))


def _classifiers(
    environment: ProcessEnvironment, env: Mapping[str, str], registry: ProviderRegistry
) -> TrainedClassifiers:
    return TrainedClassifiers(
        environment.training_dir, environment.state_dir / "models", registry, env
    )


@contextmanager
def open_runtime(
    environment: ProcessEnvironment,
    env: Mapping[str, str],
    registry: ProviderRegistry,
) -> Iterator[Runtime]:
    """Wire the agent and keep it in step with its files until the block ends.

    Raises:
        InvalidSettingsError: The settings or the glossary cannot be loaded.

    """
    settings = _settings_store(environment, registry)
    glossary = SettingsStore(Glossary, YamlFileSource(environment.config_dir / _GLOSSARY_NAME))
    models = _Models(registry, env)
    chat = SwappableChatModel(models.chat(settings.current().models))
    embedder = SwappableEmbedder(models.embedder(settings.current().models))
    unsubscribe = (
        bind_chat_to_store(settings, chat, models.chat, select=lambda s: s.models),
        bind_embedder_to_store(settings, embedder, models.embedder, select=lambda s: s.models),
    )
    snapshots = DirectorySnapshots(environment.snapshot_dir)
    classifiers = _classifiers(environment, env, registry)
    index_cache = SchemaIndexCache()
    slots = threading.BoundedSemaphore(settings.current().query.max_concurrent)
    checkpointer = open_checkpointer(environment.state_dir / "checkpoints.sqlite")

    def pin() -> AgentDeps:
        current = settings.current()
        query = current.query
        limits = IsolationLimits(
            memory_limit_mb=query.memory_limit_mb,
            threads=query.threads,
            headroom_mb=query.worker_headroom_mb,
            max_result_mb=query.max_result_mb,
        )
        return AgentDeps(
            settings=current,
            glossary=glossary.current(),
            # The implementation, not the holder: a reload during this
            # question must not change the model it is talking to.
            chat=chat.current,
            embedder=embedder.current,
            classifiers=classifiers.selecting(current.classifiers.by_task()),
            snapshots=snapshots,
            engine=IsolatedQueryEngine(limits, slots=slots),
            index_cache=index_cache,
            now=lambda: datetime.now(UTC),
        )

    def status() -> dict[str, object]:
        snapshot = snapshots.current()
        current = settings.current().models
        return {
            "snapshot_run_id": None if snapshot is None else snapshot.run_id,
            "chat_model": f"{current.chat.provider}/{current.chat.model}",
            "embedder_model": f"{current.embedder.provider}/{current.embedder.model}",
        }

    app = create_app(
        AgentService(checkpointer, pin),
        status=status,
        token=environment.token,
        extra_hosts=environment.extra_hosts,
    )
    watchers = [
        start_watching(store, environment.config_dir / name, poll=environment.poll)
        for store, name in ((settings, _SETTINGS_NAME), (glossary, _GLOSSARY_NAME))
    ]
    try:
        yield Runtime(app, pin, _Both(settings, glossary).reload, classifiers)
    finally:
        for watcher in watchers:
            watcher.stop()
        for remove in unsubscribe:
            remove()
        checkpointer.conn.close()


def serve_with_uvicorn(app: FastAPI, host: str, port: int) -> None:  # pragma: no cover - blocks
    """Run the application until the process is told to stop."""
    uvicorn.run(app, host=host, port=port, log_config=None)


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser."""
    parser = argparse.ArgumentParser(prog="vane-agent", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="serve the HTTP API")
    commands.add_parser("train", help="train the classifiers and report held-out scores")
    question = commands.add_parser("ask", help="ask a running agent a question")
    question.add_argument("question")
    question.add_argument("--option", help="the reading to pick if the agent asks back")
    question.add_argument("--url", help="base URL of the agent")
    question.add_argument("--json", action="store_true", help="print the raw reply")
    return parser


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _serve(
    environment: ProcessEnvironment,
    env: Mapping[str, str],
    registry: ProviderRegistry,
    server: Server,
) -> int:
    if environment.token is None and not _is_loopback(environment.host):
        raise ValueError(
            f"refusing to listen on {environment.host!r} without a token: "
            "set VANE_AGENT_TOKEN, or listen on 127.0.0.1"
        )
    with open_runtime(environment, env, registry) as runtime:
        _warm_up(runtime)
        restore = install_sighup(_Reload(runtime.reload))
        try:
            server(runtime.app, environment.host, environment.port)
        finally:
            restore()
    return 0


@dataclass(frozen=True)
class _Reload:
    reload: Callable[[], None]


def _warm_up(runtime: Runtime) -> None:
    """Train missing classifiers now, not during the first question."""
    deps = runtime.pin()
    try:
        deps.classifiers.injection(deps.embedder)
        deps.classifiers.answerability(deps.embedder)
    except ModelError as error:
        logger.warning(
            "the classifiers are not ready (%s); they are trained on the first question", error
        )


def _train(
    environment: ProcessEnvironment, env: Mapping[str, str], registry: ProviderRegistry
) -> int:
    settings = _settings_store(environment, registry).current()
    embedder = _Models(registry, env).embedder(settings.models)
    classifiers = _classifiers(environment, env, registry)
    print(f"embedding model: {embedder.name}")
    for task in TASKS:
        print(classifiers.train(task, embedder))
    print(f"saved under {environment.state_dir / 'models'}, fitted on all examples")
    return 0


def _configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT, handlers=[handler])
    # One line per model call is noise.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    registry_factory: Callable[[], ProviderRegistry] = default_registry,
    server: Server = serve_with_uvicorn,
) -> int:
    """Run the agent's command line.

    Args:
        argv: Arguments after the program name; defaults to ``sys.argv``.
        env: Environment variables; defaults to ``os.environ``.
        registry_factory: Provides the model providers.
        server: Runs the HTTP application.

    Returns:
        The process exit status.

    """
    args = build_parser().parse_args(argv)
    variables = os.environ if env is None else env
    try:
        environment = environment_from(variables)
        if args.command == "ask":
            return ask(
                args.question,
                url=args.url or environment.url,
                token=environment.token,
                option=args.option,
                as_json=args.json,
            )
        _configure_logging()
        if args.command == "train":
            return _train(environment, variables, registry_factory())
        return _serve(environment, variables, registry_factory(), server)
    except _EXPECTED_ERRORS as error:
        print(f"vane-agent: {error}", file=sys.stderr)
        return 1


def run() -> None:
    """Console script entry point."""
    raise SystemExit(main())
