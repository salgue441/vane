import logging
import threading
from collections.abc import Mapping

import pytest

from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_config.testing import StubSource
from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.app.build import build_chat_model, build_embedder
from vane_models.app.registry import ProviderRegistry
from vane_models.app.settings import ModelSection, ModelsSettings
from vane_models.app.swap import (
    SwappableChatModel,
    SwappableEmbedder,
    bind_chat_to_store,
    bind_embedder_to_store,
    bind_to_store,
)
from vane_models.domain.chat import ChatRequest, ChatResult, Message, Role
from vane_models.ports.chat import ChatModel
from vane_models.ports.embedder import Embedder
from vane_models.testing import ScriptedChatModel

REQUEST = ChatRequest([Message(Role.USER, "hi")])


class ServiceSettings(Settings):
    models: ModelsSettings
    log_level: str = "info"


def _raw(chat_model: str = "one", dimension: int = 8, log_level: str = "info") -> dict[str, object]:
    return {
        "log_level": log_level,
        "models": {
            "chat": {"provider": "named", "model": chat_model},
            "embedder": {"provider": "hash", "model": "h", "options": {"dimension": dimension}},
        },
    }


class _Env:
    def __init__(self) -> None:
        self.builds = 0
        self.registry = ProviderRegistry()
        self.registry.register_chat("named", self._chat)
        self.registry.register_embedder(
            "hash",
            lambda s, _e: HashingEmbedder(int(s.options["dimension"])),  # type: ignore[call-overload]
        )

    def _chat(self, section: ModelSection, _env: Mapping[str, str]) -> ChatModel:
        self.builds += 1
        return ScriptedChatModel(responder=lambda _r: section.model)


def _store(source: StubSource) -> SettingsStore[ServiceSettings]:
    return SettingsStore(ServiceSettings, source)


def _chat(store: SettingsStore[ServiceSettings], env: _Env) -> SwappableChatModel:
    swappable = SwappableChatModel(build_chat_model(store.current().models, env.registry, {}))
    bind_chat_to_store(
        store,
        swappable,
        lambda models: build_chat_model(models, env.registry, {}),
        select=lambda s: s.models,
    )
    return swappable


def test_swappables_implement_their_ports() -> None:
    assert isinstance(SwappableChatModel(ScriptedChatModel()), ChatModel)
    assert isinstance(SwappableEmbedder(HashingEmbedder(4)), Embedder)


def test_chat_model_is_rebuilt_and_swapped_when_its_section_changes() -> None:
    source, env = StubSource(_raw("one")), _Env()
    store = _store(source)
    chat = _chat(store, env)
    assert chat.complete(REQUEST).text == "one"
    source.replace(_raw("two"))
    store.reload()
    assert chat.complete(REQUEST).text == "two"


def test_unrelated_changes_do_not_rebuild() -> None:
    source, env = StubSource(_raw("one")), _Env()
    store = _store(source)
    chat = _chat(store, env)
    builds = env.builds
    source.replace(_raw("one", log_level="debug"))
    store.reload()
    assert env.builds == builds
    assert chat.complete(REQUEST).text == "one"


def test_a_failed_rebuild_keeps_the_previous_implementation_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source, env = StubSource(_raw("one")), _Env()
    store = _store(source)
    chat = _chat(store, env)
    bad = _raw("two")
    bad["models"]["chat"]["provider"] = "missing"  # type: ignore[index]
    source.replace(bad)
    with caplog.at_level(logging.ERROR):
        store.reload()
    assert chat.complete(REQUEST).text == "one"
    assert "keeping the previous" in caplog.text


def test_in_flight_calls_finish_on_the_implementation_they_started_with() -> None:
    entered, release = threading.Event(), threading.Event()

    def slow(_: ChatRequest) -> str:
        entered.set()
        assert release.wait(5)
        return "old"

    swappable = SwappableChatModel(ScriptedChatModel(responder=slow))
    results: list[ChatResult] = []
    worker = threading.Thread(target=lambda: results.append(swappable.complete(REQUEST)))
    worker.start()
    assert entered.wait(5)
    swappable.swap(ScriptedChatModel(responder=lambda _: "new"))
    assert swappable.complete(REQUEST).text == "new"
    release.set()
    worker.join(5)
    assert results[0].text == "old"


def test_concurrent_calls_and_swaps_never_fail() -> None:
    swappable = SwappableChatModel(ScriptedChatModel(responder=lambda _: "0"))
    failures: list[BaseException] = []
    seen: set[str] = set()
    stop = threading.Event()

    def caller() -> None:
        try:
            while not stop.is_set():
                seen.add(swappable.complete(REQUEST).text)
        except BaseException as error:
            failures.append(error)

    threads = [threading.Thread(target=caller) for _ in range(6)]
    for thread in threads:
        thread.start()
    for generation in range(1, 200):
        swappable.swap(ScriptedChatModel(responder=lambda _, g=str(generation): g))  # type: ignore[misc]
    stop.set()
    for thread in threads:
        thread.join(5)
    assert failures == []
    assert seen <= {str(i) for i in range(200)}
    assert seen


def test_embedder_is_swapped_when_its_section_changes() -> None:
    source, env = StubSource(_raw(dimension=8)), _Env()
    store = _store(source)
    embedder = SwappableEmbedder(build_embedder(store.current().models, env.registry, {}))
    bind_embedder_to_store(
        store,
        embedder,
        lambda models: build_embedder(models, env.registry, {}),
        select=lambda s: s.models,
    )
    assert embedder.dimension == 8
    source.replace(_raw(dimension=16))
    store.reload()
    assert embedder.dimension == 16
    assert len(embedder.embed(["a"])[0]) == 16


def test_unsubscribe_stops_swapping() -> None:
    source = StubSource(_raw("one"))
    store = _store(source)
    target = SwappableChatModel(ScriptedChatModel(responder=lambda _: "first"))
    unbind = bind_to_store(
        store,
        target,
        select=lambda s: s.models.chat,
        build=lambda section: ScriptedChatModel(responder=lambda _: section.model),
    )
    unbind()
    source.replace(_raw("two"))
    store.reload()
    assert target.complete(REQUEST).text == "first"
