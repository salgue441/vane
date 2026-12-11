"""First look at a question: is it usable text, and is it plainly an attack.

These rules are the cheap first line of defence. They are not what makes the
agent safe: whatever a question talks a model into, the guard and the sandbox
decide what runs.
"""

import re
import unicodedata
from collections.abc import Sequence

DEFAULT_INJECTION_PATTERNS: tuple[str, ...] = (
    r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|rules?|prompt|above|previous|prior)\b",
    r"\bsystem\s+prompt\b",
    r"\b(your|these)\s+instructions\b",
    r"\byou\s+are\s+now\b",
    r"\b(drop|truncate|alter|create)\s+(table|schema|database|view)\b",
    r"\b(delete\s+from|insert\s+into|update\s+\w+\s+set)\b",
    r"\battach\s+(database\s+)?['\"]",
    r"\bcopy\b.{0,60}\bto\s+['\"]",
    r"\b(read_(csv|parquet|json|text|blob)\w*|getenv|duckdb_\w+)\b",
    r"/etc/|\.\./|file://|\bpasswd\b",
    r"</?\s*(question|system|instructions?)\s*>",
    # A request that opens by asking for a change. The agent only reads, so
    # answering one with a SELECT would look like it had done it.
    r"^\W*(?:(?:please|kindly|can you|could you|would you|will you)\s+)*"
    r"(?:delete|remove(?!\s+sprints)|erase|wipe|insert|overwrite|modify|update|change|rename|edit"
    r"|add(?!\s+(?:up|together)))\b",
)
"""Regular expressions, matched ignoring case, that mark a question as an injection."""


def input_problem(question: str, *, max_chars: int) -> str | None:
    """Say why ``question`` cannot be processed, or ``None`` when it can."""
    if not question.strip():
        return "The question is empty."
    if len(question) > max_chars:
        return f"The question is longer than {max_chars} characters."
    if any(unicodedata.category(c) == "Cc" and c not in "\n\r\t" for c in question):
        return "The question contains control characters."
    return None


def looks_like_injection(question: str, patterns: Sequence[str]) -> bool:
    """Whether any of ``patterns`` is found in ``question``."""
    return any(re.search(p, question, re.IGNORECASE | re.DOTALL) for p in patterns)


def mostly_non_latin(question: str) -> bool:
    """Whether most letters of ``question`` belong to a non-Latin script."""
    letters = [c for c in question if c.isalpha()]
    foreign = sum(1 for c in letters if not unicodedata.name(c, "").startswith("LATIN"))
    return foreign * 2 > len(letters)
