"""Embedder for servers exposing the ``/embeddings`` wire format."""

from vane_models.adapters.embedding_support import (
    DEFAULT_BATCH_SIZE,
    BatchedEmbedder,
    to_embeddings,
)
from vane_models.adapters.http import JsonHttp
from vane_models.domain.embedding import Embedding
from vane_models.domain.errors import ModelOutputError


class OpenAICompatibleEmbedder(BatchedEmbedder):
    """``Embedder`` over ``POST {base_url}/embeddings``."""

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
            model: Embedding model name, supplied by configuration.
            http: Client bound to the base URL (with version prefix and credentials).
            dimension: Known vector length, or None to learn it on first use.
            batch_size: Largest number of texts per request.

        """
        super().__init__(dimension=dimension, batch_size=batch_size)
        self._model = model
        self._http = http

    def _embed_batch(self, texts: list[str]) -> list[Embedding]:
        reply = self._http.post("/embeddings", {"model": self._model, "input": texts})
        data = reply.get("data")
        if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
            raise ModelOutputError("reply has no embedding data")
        ordered = _in_index_order(data, len(texts))
        return to_embeddings([entry.get("embedding") for entry in ordered], len(texts))


def _in_index_order(data: list[dict[str, object]], count: int) -> list[dict[str, object]]:
    by_index = {entry.get("index"): entry for entry in data}
    if set(by_index) != set(range(count)):
        raise ModelOutputError("embedding indexes do not match the inputs")
    return [by_index[i] for i in range(count)]
