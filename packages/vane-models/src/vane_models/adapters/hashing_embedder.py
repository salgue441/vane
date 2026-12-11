"""Deterministic, network-free embedder for tests and as a fallback."""

from collections.abc import Sequence

from vane_models.domain.embedding import Embedding
from vane_models.domain.hashing import hash_embedding

DEFAULT_DIMENSION = 256


class HashingEmbedder:
    """``Embedder`` using signed feature hashing; no model, no I/O."""

    def __init__(self, dimension: int = DEFAULT_DIMENSION) -> None:
        """Create the embedder.

        Raises:
            ValueError: ``dimension`` is not positive.

        """
        if dimension <= 0:
            raise ValueError("dimension must be positive")
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        """Length of every vector."""
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed each text; the result is aligned with ``texts``."""
        return [hash_embedding(text, self._dimension) for text in texts]
