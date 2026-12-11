"""Thread-safe holders that let a running service change models without restarting."""

import logging
import threading
from collections.abc import Callable, Sequence
from typing import Protocol

from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_models.app.build import build_chat_model, build_embedder
from vane_models.app.registry import Environment, ProviderRegistry
from vane_models.app.settings import ModelsSettings
from vane_models.domain.chat import ChatRequest, ChatResult
from vane_models.domain.embedding import Embedding
from vane_models.ports.chat import ChatModel
from vane_models.ports.embedder import Embedder
from vane_models.ports.usage import UsageRecorder

logger = logging.getLogger(__name__)


class _Swappable[P](Protocol):
    def swap(self, new: P) -> None: ...


class _Holder[P]:
    """Holds the current implementation behind a lock."""

    def __init__(self, initial: P) -> None:
        self._lock = threading.Lock()
        self._current = initial

    @property
    def current(self) -> P:
        """The implementation new calls will use."""
        with self._lock:
            return self._current

    def swap(self, new: P) -> None:
        """Make ``new`` the implementation for calls that start from now on."""
        with self._lock:
            self._current = new


class SwappableChatModel(_Holder[ChatModel]):
    """A ``ChatModel`` delegating to a replaceable implementation.

    A call reads the implementation once, so a call in flight when ``swap`` runs
    finishes on the implementation it started with.
    """

    def complete(self, request: ChatRequest) -> ChatResult:
        """Delegate to the current implementation."""
        return self.current.complete(request)


class SwappableEmbedder(_Holder[Embedder]):
    """An ``Embedder`` delegating to a replaceable implementation."""

    @property
    def dimension(self) -> int:
        """Dimension of the current implementation."""
        return self.current.dimension

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Delegate to the current implementation."""
        return self.current.embed(texts)


def bind_to_store[T: Settings, S, P](
    store: SettingsStore[T],
    target: _Swappable[P],
    *,
    select: Callable[[T], S],
    build: Callable[[S], P],
    key: Callable[[S], object] = lambda selected: selected,
) -> Callable[[], None]:
    """Rebuild and swap ``target`` when the relevant part of the settings changes.

    ``select`` picks the part of the settings the implementation depends on and
    ``build`` creates an implementation from it. ``key`` narrows what counts as
    a change (by default the whole selection). A reload that leaves the key
    equal does nothing. A failing ``build`` is logged and the previous
    implementation stays in service.

    Returns:
        A function that removes the subscription.

    """

    def on_change(previous: T, current: T) -> None:
        wanted = select(current)
        if key(select(previous)) == key(wanted):
            return
        try:
            replacement = build(wanted)
        except Exception:
            logger.exception("model rebuild failed; keeping the previous implementation")
            return
        target.swap(replacement)
        logger.info("model implementation swapped")

    return store.subscribe(on_change)


def bind_chat_to_store[T: Settings](
    store: SettingsStore[T],
    target: SwappableChatModel,
    registry: ProviderRegistry,
    env: Environment,
    *,
    select: Callable[[T], ModelsSettings],
    recorder: UsageRecorder | None = None,
) -> Callable[[], None]:
    """Keep ``target`` in step with the chat, retry and price settings."""
    return bind_to_store(
        store,
        target,
        select=select,
        build=lambda models: build_chat_model(models, registry, env, recorder=recorder),
        key=lambda models: (models.chat, models.retry, models.prices),
    )


def bind_embedder_to_store[T: Settings](
    store: SettingsStore[T],
    target: SwappableEmbedder,
    registry: ProviderRegistry,
    env: Environment,
    *,
    select: Callable[[T], ModelsSettings],
) -> Callable[[], None]:
    """Keep ``target`` in step with the embedder and retry settings."""
    return bind_to_store(
        store,
        target,
        select=select,
        build=lambda models: build_embedder(models, registry, env),
        key=lambda models: (models.embedder, models.retry),
    )
