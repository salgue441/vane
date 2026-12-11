"""Feature hashing of text into fixed-size vectors."""

import hashlib
import math
import re

from vane_models.domain.embedding import Embedding

_TOKEN = re.compile(r"\w+")


def _bucket(token: str, dimension: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    sign = 1.0 if value & 1 else -1.0
    return (value >> 1) % dimension, sign


def hash_embedding(text: str, dimension: int) -> Embedding:
    """Embed ``text`` by signed feature hashing of its lower-cased word tokens.

    The result is L2-normalised; text without word tokens maps to the zero vector.
    Identical on every machine and process (the hash is not salted).
    """
    vector = [0.0] * dimension
    for token in _TOKEN.findall(text.lower()):
        index, sign = _bucket(token, dimension)
        vector[index] += sign
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0.0:
        return tuple(vector)
    return tuple(x / norm for x in vector)
