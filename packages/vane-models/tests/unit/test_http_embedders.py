import json
from collections.abc import Callable

import httpx
import pytest

from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_embedder import OllamaEmbedder
from vane_models.adapters.openai_embedder import OpenAICompatibleEmbedder
from vane_models.domain.errors import ModelOutputError
from vane_models.ports.embedder import Embedder


def _vector(text: str, dim: int = 3) -> list[float]:
    return [float(len(text)), float(ord(text[0])) if text else 0.0, 1.0][:dim]


class _Server:
    """Serves embeddings for both wire formats and records request bodies."""

    def __init__(self, shape: str, *, dim: int = 3) -> None:
        self.shape = shape
        self.dim = dim
        self.bodies: list[dict[str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.bodies.append(body)
        texts: list[str] = body["input"]
        vectors = [_vector(t, self.dim) for t in texts]
        if self.shape == "ollama":
            assert request.url.path == "/api/embed"
            return httpx.Response(200, json={"embeddings": vectors})
        assert request.url.path == "/v1/embeddings"
        data = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
        return httpx.Response(200, json={"data": list(reversed(data))})


def _make(shape: str, handler: Callable[[httpx.Request], httpx.Response], **kw: object) -> Embedder:
    transport = httpx.MockTransport(handler)
    if shape == "ollama":
        http = JsonHttp("http://o:1", timeout_seconds=5, transport=transport)
        return OllamaEmbedder("m", http=http, **kw)  # type: ignore[arg-type]
    http = JsonHttp("http://o:1/v1", timeout_seconds=5, transport=transport)
    return OpenAICompatibleEmbedder("m", http=http, **kw)  # type: ignore[arg-type]


@pytest.fixture(params=["ollama", "openai"])
def shape(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def test_embeds_in_order_as_tuples(shape: str) -> None:
    embedder = _make(shape, _Server(shape))
    assert embedder.embed(["a", "bcd"]) == [(1.0, 97.0, 1.0), (3.0, 98.0, 1.0)]


def test_sends_model_and_inputs(shape: str) -> None:
    server = _Server(shape)
    _make(shape, server).embed(["a"])
    assert server.bodies == [{"model": "m", "input": ["a"]}]


def test_empty_input_makes_no_call(shape: str) -> None:
    server = _Server(shape)
    assert _make(shape, server).embed([]) == []
    assert server.bodies == []


def test_dimension_is_probed_lazily_and_cached(shape: str) -> None:
    server = _Server(shape)
    embedder = _make(shape, server)
    assert embedder.dimension == 3
    assert embedder.dimension == 3
    assert len(server.bodies) == 1


def test_configured_dimension_needs_no_probe(shape: str) -> None:
    server = _Server(shape)
    assert _make(shape, server, dimension=3).dimension == 3
    assert server.bodies == []


def test_batches_are_split_and_reassembled(shape: str) -> None:
    server = _Server(shape)
    texts = ["a", "bb", "ccc", "dddd", "eeeee"]
    vectors = _make(shape, server, batch_size=2).embed(texts)
    assert [len(b["input"]) for b in server.bodies] == [2, 2, 1]  # type: ignore[arg-type]
    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_wrong_vector_count_is_an_output_error(shape: str) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [], "data": []})

    with pytest.raises(ModelOutputError):
        _make(shape, handler).embed(["a"])


def test_inconsistent_dimension_is_an_output_error(shape: str) -> None:
    embedder = _make(shape, _Server(shape), dimension=5)
    with pytest.raises(ModelOutputError, match="dimension"):
        embedder.embed(["a"])


@pytest.mark.parametrize(
    "bad",
    [
        {"embeddings": "x", "data": "x"},
        {"embeddings": [["a"]], "data": [{"index": 0, "embedding": ["a"]}]},
        {},
    ],
)
def test_malformed_reply_is_an_output_error(shape: str, bad: dict[str, object]) -> None:
    with pytest.raises(ModelOutputError):
        _make(shape, lambda _: httpx.Response(200, json=bad)).embed(["a"])


def test_openai_index_gaps_are_an_output_error() -> None:
    reply = {"data": [{"index": 5, "embedding": [1.0]}]}
    with pytest.raises(ModelOutputError):
        _make("openai", lambda _: httpx.Response(200, json=reply)).embed(["a"])


@pytest.mark.parametrize("kwargs", [{"batch_size": 0}, {"dimension": 0}])
def test_sizes_must_be_positive(shape: str, kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="positive"):
        _make(shape, _Server(shape), **kwargs)
