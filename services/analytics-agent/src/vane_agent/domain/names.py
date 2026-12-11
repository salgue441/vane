"""Identifier comparison the way DuckDB does it."""

_ASCII_LOWER = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def fold(name: str) -> str:
    """Lowercase ASCII letters only.

    ``str.lower`` also maps some non-ASCII characters onto ASCII letters (the
    Kelvin sign onto ``k``), which would make two names equal here that the
    engine keeps apart.

    Args:
        name: An identifier.

    Returns:
        The identifier with ``A-Z`` lowercased and everything else unchanged.

    """
    return name.translate(_ASCII_LOWER)
