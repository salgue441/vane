import math

import pytest

from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.ports.embedder import Embedder


def _norm(vector: tuple[float, ...]) -> float:
    return math.sqrt(sum(x * x for x in vector))


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_is_an_embedder_with_fixed_dimension() -> None:
    embedder = HashingEmbedder(dimension=64)
    assert isinstance(embedder, Embedder)
    assert embedder.dimension == 64
    assert all(len(v) == 64 for v in embedder.embed(["a b", "c"]))


def test_is_deterministic_across_instances() -> None:
    assert HashingEmbedder(32).embed(["hello world"]) == HashingEmbedder(32).embed(["hello world"])


def test_vectors_are_l2_normalised() -> None:
    (vector,) = HashingEmbedder(128).embed(["fastest lap in monaco"])
    assert _norm(vector) == pytest.approx(1.0)


def test_text_without_tokens_embeds_to_zeros() -> None:
    (vector,) = HashingEmbedder(8).embed(["  !!! "])
    assert vector == (0.0,) * 8


def test_empty_input_gives_empty_output() -> None:
    assert HashingEmbedder().embed([]) == []


def test_order_is_preserved() -> None:
    embedder = HashingEmbedder(64)
    batch = embedder.embed(["alpha", "beta"])
    assert batch == [embedder.embed(["alpha"])[0], embedder.embed(["beta"])[0]]


def test_case_and_punctuation_are_ignored() -> None:
    embedder = HashingEmbedder(64)
    assert embedder.embed(["Hello, World!"]) == embedder.embed(["hello world"])


def test_similar_texts_are_closer_than_unrelated_ones() -> None:
    a, b, c = HashingEmbedder(256).embed(
        ["fastest lap monaco", "fastest lap at monaco", "pit stop strategy"]
    )
    assert _cosine(a, b) > _cosine(a, c)


def test_rejects_non_positive_dimension() -> None:
    with pytest.raises(ValueError, match="dimension"):
        HashingEmbedder(0)
