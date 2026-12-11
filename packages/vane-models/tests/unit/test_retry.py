from collections.abc import Sequence

import pytest

from vane_models.app.retry import RetryingChatModel, RetryingEmbedder, RetryPolicy
from vane_models.domain.chat import ChatRequest, Message, Role
from vane_models.domain.embedding import Embedding
from vane_models.domain.errors import (
    ModelOutputError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)
from vane_models.ports.chat import ChatModel
from vane_models.ports.embedder import Embedder
from vane_models.testing import ScriptedChatModel

REQUEST = ChatRequest([Message(Role.USER, "hi")])


class _Sleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def _retrying(
    script: list[str | Exception], sleeper: _Sleeper, **policy: float
) -> tuple[RetryingChatModel, ScriptedChatModel]:
    inner = ScriptedChatModel(script)
    settings = {"max_attempts": 3, "base_delay_seconds": 1.0, "max_delay_seconds": 10.0} | policy
    model = RetryingChatModel(inner, RetryPolicy(**settings), sleep=sleeper, rng=lambda: 1.0)  # type: ignore[arg-type]
    return model, inner


def test_conforms_to_the_port() -> None:
    assert isinstance(_retrying(["x"], _Sleeper())[0], ChatModel)


def test_success_needs_no_retry() -> None:
    sleeper = _Sleeper()
    model, inner = _retrying(["ok"], sleeper)
    assert model.complete(REQUEST).text == "ok"
    assert len(inner.requests) == 1
    assert sleeper.delays == []


def test_retries_retryable_errors_with_exponential_backoff() -> None:
    sleeper = _Sleeper()
    model, inner = _retrying(
        [ProviderUnavailableError("a"), ProviderUnavailableError("b"), "ok"], sleeper
    )
    assert model.complete(REQUEST).text == "ok"
    assert len(inner.requests) == 3
    assert sleeper.delays == [1.0, 2.0]


def test_delay_is_capped() -> None:
    sleeper = _Sleeper()
    errors: list[str | Exception] = [*[ProviderUnavailableError("x")] * 5, "ok"]
    model, _ = _retrying(errors, sleeper, max_attempts=6, max_delay_seconds=3.0)
    model.complete(REQUEST)
    assert sleeper.delays == [1.0, 2.0, 3.0, 3.0, 3.0]


def test_jitter_scales_the_delay() -> None:
    sleeper = _Sleeper()
    inner = ScriptedChatModel([ProviderUnavailableError("x"), "ok"])
    policy = RetryPolicy(max_attempts=2, base_delay_seconds=4.0, max_delay_seconds=60.0)
    RetryingChatModel(inner, policy, sleep=sleeper, rng=lambda: 0.25).complete(REQUEST)
    assert sleeper.delays == [1.0]


def test_gives_up_after_max_attempts_with_the_last_error() -> None:
    sleeper = _Sleeper()
    model, inner = _retrying([ProviderUnavailableError(str(i)) for i in range(3)], sleeper)
    with pytest.raises(ProviderUnavailableError, match="2"):
        model.complete(REQUEST)
    assert len(inner.requests) == 3
    assert len(sleeper.delays) == 2


@pytest.mark.parametrize("error", [ProviderRequestError("no"), ModelOutputError("bad")])
def test_does_not_retry_non_retryable_errors(error: Exception) -> None:
    sleeper = _Sleeper()
    model, inner = _retrying([error, "ok"], sleeper)
    with pytest.raises(type(error)):
        model.complete(REQUEST)
    assert len(inner.requests) == 1
    assert sleeper.delays == []


def test_honours_retry_after_up_to_the_cap() -> None:
    sleeper = _Sleeper()
    model, _ = _retrying(
        [
            ProviderRateLimitedError("x", retry_after=7.0),
            ProviderRateLimitedError("y", retry_after=99.0),
            "ok",
        ],
        sleeper,
    )
    model.complete(REQUEST)
    assert sleeper.delays == [7.0, 10.0]


def test_policy_validation() -> None:
    with pytest.raises(ValueError, match="max_attempts"):
        RetryPolicy(max_attempts=0)


class _FlakyEmbedder:
    dimension = 2

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        self.calls += 1
        if self.calls <= self.failures:
            raise ProviderUnavailableError("down")
        return [(1.0, 2.0) for _ in texts]


def test_embedder_retries_and_exposes_dimension() -> None:
    inner = _FlakyEmbedder(failures=2)
    sleeper = _Sleeper()
    embedder = RetryingEmbedder(inner, RetryPolicy(), sleep=sleeper, rng=lambda: 0.0)
    assert isinstance(embedder, Embedder)
    assert embedder.embed(["a"]) == [(1.0, 2.0)]
    assert embedder.dimension == 2
    assert inner.calls == 3


def test_policy_rejects_negative_delays() -> None:
    with pytest.raises(ValueError, match="delays"):
        RetryPolicy(base_delay_seconds=-1.0)
