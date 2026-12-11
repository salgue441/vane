"""Recognising text that names a file, a glob or a URL."""

import re

_PATHLIKE = re.compile(
    r"""
    ^\s*(?:
        [/~\\]                      # absolute, home or UNC path
      | \.{1,2}[/\\]                # relative path
      | [A-Za-z]:[/\\]              # drive letter
    )
  | ://                             # any URL scheme
  | [/\\][^/\\]*\*                  # glob below a directory
  | \.(?:parquet|csv|tsv|json|jsonl|ndjson|txt|db|duckdb|sqlite|xlsx|gz|zst)\s*$
    """,
    re.VERBOSE | re.IGNORECASE,
)


def looks_like_path(text: str) -> bool:
    """Whether ``text`` looks like a file path, glob or URL.

    Used to tell a string argument that could reach the filesystem or the
    network from ordinary text. It errs towards saying yes.

    Args:
        text: A string literal or a quoted identifier.

    Returns:
        ``True`` for absolute, home-relative and relative paths, drive and UNC
        paths, URLs, globs and names with a data-file extension.

    """
    return _PATHLIKE.search(text) is not None
