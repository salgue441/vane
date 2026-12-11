"""Keyword and regular-expression rules for text classification."""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Rule:
    """Assigns ``label`` to texts containing a keyword or matching a pattern.

    Keywords match whole words or phrases, case-insensitively. Patterns are
    regular expressions searched case-insensitively. Patterns come from trusted
    configuration, not from user input.
    """

    label: str
    keywords: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    _compiled: tuple[re.Pattern[str], ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Compile the conditions, rejecting an empty or invalid rule."""
        if not self.keywords and not self.patterns:
            raise ValueError("a rule needs at least one keyword or pattern")
        sources = [rf"\b{re.escape(k)}\b" for k in self.keywords] + list(self.patterns)
        try:
            compiled = tuple(re.compile(s, re.IGNORECASE) for s in sources)
        except re.error as error:
            raise ValueError(f"invalid pattern in rule {self.label!r}: {error}") from error
        object.__setattr__(self, "_compiled", compiled)

    def matches(self, text: str) -> bool:
        """Whether any keyword or pattern is found in ``text``."""
        return any(condition.search(text) for condition in self._compiled)
