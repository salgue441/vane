"""Every Embedder implementation must pass this suite (substitutability)."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_embedder import OllamaEmbedder
from vane_models.adapters.openai_embedder import OpenAICompatibleEmbedder
from vane_models.app.retry import RetryingEmbedder, RetryPolicy
from vane_models.app.swap import SwappableEmbedder
from vane_models.domain.embedding import Embedding
from vane_models.ports.embedder import Embedder
from vane_models.testing import fake_ollama_transport, fake_openai_transport

TEXTS = ["fastest lap at monza", "who won the 2021 championship", "pit stop strategy"]


@dataclass(frozen=True)
class Subject:
    """An embedder under test and whether it promises bit-identical repeats."""

    embedder: Embedder
    exact: bool


def _cosine(a: Embedding, b: Embedding) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 1.0


def _ollama_fake() -> Subject:
    http = JsonHttp("http://fake", timeout_seconds=5, transport=fake_ollama_transport())
    return Subject(OllamaEmbedder("test-model", http=http), exact=True)


def _openai_fake() -> Subject:
    http = JsonHttp("http://fake/v1", timeout_seconds=5, transport=fake_openai_transport())
    return Subject(OpenAICompatibleEmbedder("test-model", http=http, batch_size=2), exact=True)


def _retrying() -> Subject:
    policy = RetryPolicy(max_attempts=2, base_delay_seconds=0.0)
    inner = _ollama_fake().embedder
    return Subject(RetryingEmbedder(inner, policy, sleep=lambda _: None), exact=True)


_FAKES: dict[str, Callable[[], Subject]] = {
    "hashing": lambda: Subject(HashingEmbedder(32), exact=True),
    "ollama-fake-http": _ollama_fake,
    "openai-compatible-fake-http": _openai_fake,
    "retrying-decorator": _retrying,
    "swappable-holder": lambda: Subject(SwappableEmbedder(HashingEmbedder(16)), exact=True),
}


@pytest.fixture(
    params=[
        *_FAKES,
        pytest.param("ollama-real", marks=pytest.mark.ollama),
        pytest.param("openai-compatible-real-ollama-v1", marks=pytest.mark.ollama),
    ]
)
def subject(request: pytest.FixtureRequest) -> Subject:
    name: str = request.param
    if name in _FAKES:
        return _FAKES[name]()
    request.getfixturevalue("ollama_models")
    model: str = request.getfixturevalue("ollama_embed_model")
    request.getfixturevalue("require_ollama_model")(model)
    url: str = request.getfixturevalue("ollama_url")
    if "openai" in name:
        http = JsonHttp(url + "/v1", timeout_seconds=120)
        return Subject(OpenAICompatibleEmbedder(model, http=http), exact=False)
    return Subject(OllamaEmbedder(model, http=JsonHttp(url, timeout_seconds=120)), exact=False)


def test_is_an_embedder(subject: Subject) -> None:
    assert isinstance(subject.embedder, Embedder)


def test_every_vector_has_the_declared_dimension(subject: Subject) -> None:
    vectors = subject.embedder.embed(TEXTS)
    assert len(vectors) == len(TEXTS)
    assert subject.embedder.dimension > 0
    assert {len(v) for v in vectors} == {subject.embedder.dimension}
    assert all(isinstance(x, float) for v in vectors for x in v)


def test_embedding_is_repeatable(subject: Subject) -> None:
    first = subject.embedder.embed(TEXTS)
    second = subject.embedder.embed(TEXTS)
    if subject.exact:
        assert first == second
    else:
        assert all(_cosine(a, b) > 0.999 for a, b in zip(first, second, strict=True))


def test_batch_order_is_preserved(subject: Subject) -> None:
    batch = subject.embedder.embed(TEXTS)
    singles = [subject.embedder.embed([text])[0] for text in TEXTS]
    assert all(_cosine(a, b) > 0.999 for a, b in zip(batch, singles, strict=True))
    assert _cosine(batch[0], batch[1]) < 0.9999


def test_empty_input_gives_empty_output(subject: Subject) -> None:
    assert subject.embedder.embed([]) == []
