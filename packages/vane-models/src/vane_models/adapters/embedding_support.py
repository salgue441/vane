"""Helpers shared by the HTTP embedders."""

from abc import ABC, abstractmethod
from collections.abc import Sequence

from vane_models.domain.embedding import Embedding
from vane_models.domain.errors import ModelOutputError

DEFAULT_BATCH_SIZE = 64


def to_embeddings(raw: object, expected_count: int) -> list[Embedding]:
    """Validate a decoded list of vectors and convert it to tuples.

    Raises:
        ModelOutputError: The count is wrong or an entry is not a list of numbers.

    """
    if not isinstance(raw, list) or len(raw) != expected_count:
        raise ModelOutputError(f"expected {expected_count} embeddings")
    return [_to_vector(entry) for entry in raw]


def _to_vector(entry: object) -> Embedding:
    if not isinstance(entry, list) or not all(
        isinstance(x, int | float) and not isinstance(x, bool) for x in entry
    ):
        raise ModelOutputError("embedding is not a list of numbers")
    return tuple(float(x) for x in entry)


class BatchedEmbedder(ABC):
    """Splits input into batches, checks dimensions and learns the dimension lazily.

    Subclasses give ``_embed_batch``; the public behaviour is the ``Embedder`` port.
    """

    def __init__(self, *, dimension: int | None, batch_size: int) -> None:
        """Create the base.

        Args:
            dimension: Known vector length, or None to learn it on first use.
            batch_size: Largest number of texts per request.

        Raises:
            ValueError: A size is not positive.

        """
        if batch_size <= 0 or (dimension is not None and dimension <= 0):
            raise ValueError("dimension and batch_size must be positive")
        self._dimension = dimension
        self._batch_size = batch_size

    @property
    def dimension(self) -> int:
        """Vector length; probes the provider once if it is not configured."""
        if self._dimension is None:
            return len(self.embed(["dimension probe"])[0])
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed ``texts`` in order."""
        vectors: list[Embedding] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            vectors.extend(self._checked(self._embed_batch(batch)))
        return vectors

    @abstractmethod
    def _embed_batch(self, texts: list[str]) -> list[Embedding]:
        """Embed one batch with the provider."""
        ...

    def _checked(self, vectors: list[Embedding]) -> list[Embedding]:
        for vector in vectors:
            if self._dimension is None:
                self._dimension = len(vector)
            elif len(vector) != self._dimension:
                raise ModelOutputError(
                    f"embedding dimension {len(vector)} differs from {self._dimension}"
                )
        return vectors
