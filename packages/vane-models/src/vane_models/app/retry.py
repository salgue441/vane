"""Retry decorators for ports whose calls can fail transiently."""

import math
import random
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from vane_models.domain.chat import ChatRequest, ChatResult
from vane_models.domain.embedding import Embedding
from vane_models.domain.errors import ModelError, ProviderRateLimitedError
from vane_models.ports.chat import ChatModel
from vane_models.ports.embedder import Embedder

type Sleeper = Callable[[float], None]
type Random01 = Callable[[], float]


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """How often and how long to wait between attempts.

    Attributes:
        max_attempts: Total tries including the first.
        base_delay_seconds: Backoff ceiling before the first retry; doubles each time.
        max_delay_seconds: Upper bound of any single wait.

    """

    max_attempts: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        """Validate the policy."""
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("delays must be non-negative")

    def delay(self, attempt: int, error: ModelError, jitter: float) -> float:
        """Seconds to wait after the ``attempt``-th failure (1-based).

        Full jitter: a random share of the exponential ceiling. A provider's
        ``retry_after`` is a floor, still bounded by ``max_delay_seconds``.
        """
        ceiling = min(self.max_delay_seconds, self.base_delay_seconds * math.pow(2.0, attempt - 1))
        wait = jitter * ceiling
        if isinstance(error, ProviderRateLimitedError) and error.retry_after is not None:
            wait = max(wait, error.retry_after)
        return min(wait, self.max_delay_seconds)


def _run[T](call: Callable[[], T], policy: RetryPolicy, sleep: Sleeper, rng: Random01) -> T:
    attempt = 1
    while True:
        try:
            return call()
        except ModelError as error:
            if not error.retryable or attempt >= policy.max_attempts:
                raise
            sleep(policy.delay(attempt, error, rng()))
            attempt += 1


@dataclass(frozen=True, slots=True)
class RetryRuntime:
    """The clock-and-dice side of retrying, replaceable in tests.

    Attributes:
        sleep: Waits for the given number of seconds.
        rng: Returns a float in [0, 1) used as jitter.

    """

    sleep: Sleeper = time.sleep
    rng: Random01 = random.random


class RetryingChatModel:
    """``ChatModel`` that retries retryable errors with jittered backoff."""

    def __init__(
        self,
        inner: ChatModel,
        policy: RetryPolicy,
        *,
        sleep: Sleeper = time.sleep,
        rng: Random01 = random.random,
    ) -> None:
        """Wrap ``inner``; ``sleep`` and ``rng`` are injectable for tests."""
        self._inner = inner
        self._policy = policy
        self._sleep = sleep
        self._rng = rng

    def complete(self, request: ChatRequest) -> ChatResult:
        """Complete ``request``, retrying while the error is retryable."""
        return _run(lambda: self._inner.complete(request), self._policy, self._sleep, self._rng)


class RetryingEmbedder:
    """``Embedder`` that retries retryable errors with jittered backoff."""

    def __init__(
        self,
        inner: Embedder,
        policy: RetryPolicy,
        *,
        sleep: Sleeper = time.sleep,
        rng: Random01 = random.random,
    ) -> None:
        """Wrap ``inner``; ``sleep`` and ``rng`` are injectable for tests."""
        self._inner = inner
        self._policy = policy
        self._sleep = sleep
        self._rng = rng

    @property
    def dimension(self) -> int:
        """The wrapped embedder's dimension (itself retried when it probes)."""
        return _run(lambda: self._inner.dimension, self._policy, self._sleep, self._rng)

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed ``texts``, retrying while the error is retryable."""
        return _run(lambda: self._inner.embed(texts), self._policy, self._sleep, self._rng)
