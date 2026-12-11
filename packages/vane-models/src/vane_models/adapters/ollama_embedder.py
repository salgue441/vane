"""Embedder for the Ollama ``/api/embed`` endpoint."""

from vane_models.adapters.embedding_support import (
    DEFAULT_BATCH_SIZE,
    BatchedEmbedder,
    to_embeddings,
)
from vane_models.adapters.http import JsonHttp
from vane_models.domain.embedding import Embedding


class OllamaEmbedder(BatchedEmbedder):
    """``Embedder`` over ``POST /api/embed``."""

    def __init__(
        self,
        model: str,
        *,
        http: JsonHttp,
        dimension: int | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        """Create the adapter.

        Args:
            model: Ollama embedding model name, supplied by configuration.
            http: Client bound to the Ollama base URL.
            dimension: Known vector length, or None to learn it on first use.
            batch_size: Largest number of texts per request.

        """
        super().__init__(dimension=dimension, batch_size=batch_size)
        self._model = model
        self._http = http

    def _embed_batch(self, texts: list[str]) -> list[Embedding]:
        reply = self._http.post("/api/embed", {"model": self._model, "input": texts})
        return to_embeddings(reply.get("embeddings"), len(texts))
