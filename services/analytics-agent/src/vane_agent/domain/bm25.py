"""BM25 Okapi in pure Python.

``rank-bm25`` was considered and not used: its last release is from 2022, it
ships no type information, and the algorithm is a dozen lines. Owning it keeps
the retrieval deterministic, typed and tested against the formula.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

_WORD = re.compile(r"[^\W_]+")


def tokenize(text: str) -> list[str]:
    """Split ``text`` into lower-case word tokens.

    Underscores and punctuation separate tokens, so ``mart_race_results``
    yields ``mart``, ``race`` and ``results``.

    Args:
        text: Any text.

    Returns:
        The tokens in order, with repeats.

    """
    return _WORD.findall(text.lower())


class Bm25Index:
    """BM25 Okapi scores of a query against a fixed set of documents.

    The inverse document frequency is ``ln(1 + (N - n + 0.5) / (n + 0.5))``,
    which is never negative.
    """

    def __init__(
        self, documents: Sequence[Sequence[str]], *, k1: float = 1.5, b: float = 0.75
    ) -> None:
        """Index tokenised documents.

        Args:
            documents: One token sequence per document.
            k1: Term-frequency saturation, at least 0.
            b: Length normalisation between 0 and 1.

        Raises:
            ValueError: ``k1`` or ``b`` is out of range.

        """
        if k1 < 0 or not 0 <= b <= 1:
            raise ValueError("k1 and b must satisfy k1 >= 0 and 0 <= b <= 1")
        self._k1 = k1
        self._b = b
        self._frequencies = [Counter(document) for document in documents]
        self._lengths = [len(document) for document in documents]
        total = sum(self._lengths)
        self._average = total / len(documents) if documents and total else 1.0
        self._document_counts = Counter(
            term for frequencies in self._frequencies for term in frequencies
        )

    def scores(self, query: Sequence[str]) -> list[float]:
        """Score every document against ``query``.

        Args:
            query: Query tokens; a repeated token counts once.

        Returns:
            One non-negative score per document, in document order.

        """
        terms = set(query)
        return [self._score(index, terms) for index in range(len(self._lengths))]

    def _score(self, index: int, terms: set[str]) -> float:
        frequencies = self._frequencies[index]
        norm = self._k1 * (1 - self._b + self._b * self._lengths[index] / self._average)
        return sum(
            self._idf(term) * frequencies[term] * (self._k1 + 1) / (frequencies[term] + norm)
            for term in terms
            if frequencies[term]
        )

    def _idf(self, term: str) -> float:
        containing = self._document_counts[term]
        return math.log(1 + (len(self._lengths) - containing + 0.5) / (containing + 0.5))
