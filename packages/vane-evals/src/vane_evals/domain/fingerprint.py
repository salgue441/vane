"""A short digest of a result, to notice when the frozen data is not the same."""

import hashlib
import json
from collections.abc import Sequence
from decimal import Decimal

_DECIMALS = 6


def fingerprint(rows: Sequence[Sequence[object]], *, ordered: bool) -> str:
    """Digest ``rows``; their order counts only when ``ordered``."""
    lines = [json.dumps([_plain(value) for value in row]) for row in rows]
    if not ordered:
        lines.sort()
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def _plain(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, int | float | Decimal):
        return round(float(value), _DECIMALS)
    return str(value)
