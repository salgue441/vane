"""Embedder port."""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from vane_models.domain.embedding import Embedding


@runtime_checkable
class Embedder(Protocol):
    """Texts in, fixed-size vectors out."""

    @property
    def dimension(self) -> int:
        """Length of every vector this embedder returns."""
        ...

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed ``texts``, preserving order; empty input gives empty output."""
        ...
