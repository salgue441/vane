"""Schema retrieval: pick the few tables a question needs, so prompts stay small.

Two rankings are fused with reciprocal rank fusion: BM25 over the words of
each table's name, description, grain and columns, and cosine similarity of
embeddings of the same text. Every tie is broken by table name, so the same
question over the same catalog always gives the same answer.
"""

import math
import threading
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from vane_agent.domain.bm25 import Bm25Index, tokenize
from vane_agent.domain.catalog import Catalog, TableInfo
from vane_models.domain.embedding import Embedding

RRF_K = 60
"""Reciprocal rank fusion constant: a hit at rank ``r`` adds ``1 / (RRF_K + r)``."""

_NAME_WEIGHT = 3


class TextEmbedder(Protocol):
    """What retrieval needs of an embedder; ``vane_models`` embedders fit."""

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed ``texts``, preserving order."""
        ...


@dataclass(frozen=True, slots=True)
class RetrievalHit:
    """A table the question may need.

    Attributes:
        table: Relation name.
        score: Reciprocal-rank-fusion score; larger is better, only comparable
            within one search.

    """

    table: str
    score: float


class SchemaIndex:
    """A searchable index of the tables of one catalog."""

    def __init__(
        self,
        names: Sequence[str],
        lexical: Bm25Index,
        vectors: Sequence[Embedding],
        embedder: TextEmbedder,
    ) -> None:
        """Create an index; use :meth:`build` instead of calling this directly."""
        self._names = list(names)
        self._lexical = lexical
        self._vectors = list(vectors)
        self._embedder = embedder

    @classmethod
    def build(cls, catalog: Catalog, embedder: TextEmbedder) -> "SchemaIndex":
        """Index every table of ``catalog``.

        Args:
            catalog: The tables to index.
            embedder: Embeds the table descriptions now and each question later.

        Returns:
            The index; searching an empty catalog finds nothing.

        """
        tables = sorted(catalog.tables.values(), key=lambda table: table.name)
        lexical = Bm25Index([_tokens(table) for table in tables])
        vectors = embedder.embed([_text(table) for table in tables]) if tables else []
        return cls([table.name for table in tables], lexical, vectors, embedder)

    def search(self, question: str, k: int) -> list[RetrievalHit]:
        """Find the ``k`` tables that best match ``question``.

        Args:
            question: The user's question.
            k: How many tables to return at most.

        Returns:
            Hits best first; empty when the question has no words or the
            catalog has no tables.

        Raises:
            ValueError: ``k`` is not positive.

        """
        if k <= 0:
            raise ValueError("k must be positive")
        tokens = tokenize(question)
        if not tokens or not self._names:
            return []
        fused: dict[str, float] = {}
        for ranking in (self._lexical_ranking(tokens), self._vector_ranking(question)):
            for rank, index in enumerate(ranking, start=1):
                name = self._names[index]
                fused[name] = fused.get(name, 0.0) + 1 / (RRF_K + rank)
        best = sorted(fused.items(), key=lambda item: (-item[1], item[0]))
        return [RetrievalHit(name, score) for name, score in best[:k]]

    def _lexical_ranking(self, tokens: list[str]) -> list[int]:
        scores = self._lexical.scores(tokens)
        matching = [index for index, score in enumerate(scores) if score > 0]
        return sorted(matching, key=lambda index: (-scores[index], self._names[index]))

    def _vector_ranking(self, question: str) -> list[int]:
        (query,) = self._embedder.embed([question])
        similarity = [_cosine(query, vector) for vector in self._vectors]
        return sorted(range(len(self._names)), key=lambda i: (-similarity[i], self._names[i]))


class SchemaIndexCache:
    """Keeps the index of the latest snapshot, rebuilding it only when that changes."""

    def __init__(self) -> None:
        """Create an empty cache."""
        self._lock = threading.Lock()
        self._key: tuple[str, Hashable] | None = None
        self._index: SchemaIndex | None = None

    def get(
        self,
        run_id: str,
        catalog: Callable[[], Catalog],
        embedder: TextEmbedder,
        *,
        embedder_key: Hashable = None,
    ) -> SchemaIndex:
        """Return the index for snapshot ``run_id``.

        Args:
            run_id: Run id of the snapshot the question runs against.
            catalog: Builds that snapshot's catalog; called only on a miss.
            embedder: Embeds descriptions and questions.
            embedder_key: Identifies the embedding model, so swapping models at
                runtime rebuilds the index; vectors of one model mean nothing
                to another.

        Returns:
            The cached index when ``run_id`` and ``embedder_key`` are the ones
            it was built for, else a new one.

        """
        key = (run_id, embedder_key)
        with self._lock:
            if self._index is None or self._key != key:
                self._index = SchemaIndex.build(catalog(), embedder)
                self._key = key
            return self._index

    def invalidate(self) -> None:
        """Drop the cached index so the next call rebuilds it."""
        with self._lock:
            self._key = None
            self._index = None


def _tokens(table: TableInfo) -> list[str]:
    name = tokenize(table.name)
    parts: Iterable[str] = [table.description, table.grain]
    columns = [text for column in table.columns for text in (column.name, column.description)]
    words = [token for text in (*parts, *columns) for token in tokenize(text)]
    return [*name * _NAME_WEIGHT, *words]


def _text(table: TableInfo) -> str:
    columns = ", ".join(
        f"{column.name} ({column.description})" if column.description else column.name
        for column in table.columns
    )
    return f"{table.name}: {table.description} {table.grain}. Columns: {columns}"


def _cosine(left: Embedding, right: Embedding) -> float:
    norm = math.sqrt(sum(x * x for x in left)) * math.sqrt(sum(y * y for y in right))
    if norm == 0.0:
        return 0.0
    return sum(x * y for x, y in zip(left, right, strict=True)) / norm
