"""The business glossary: what F1 words mean here, and which ones are ambiguous.

The glossary is data (``config/glossary.yaml``), so a definition or a new
ambiguous term is a file edit that takes effect without a restart.
"""

import re
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from vane_config.domain.settings import Settings

_MIN_OPTIONS = 2


def _compiled(patterns: tuple[str, ...]) -> tuple[str, ...]:
    """Return ``patterns`` once every one of them is a valid regular expression."""
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as error:
            raise ValueError(f"invalid pattern: {error}") from error
    return patterns


class GlossaryOption(Settings):
    """One way to read an ambiguous term.

    Attributes:
        label: Short name the user picks.
        meaning: What the option means, shown to the user.
        hint_for_sql: How to compute it, shown to the model that writes SQL.

    """

    label: Annotated[str, Field(min_length=1, max_length=60)]
    meaning: Annotated[str, Field(min_length=1)]
    hint_for_sql: Annotated[str, Field(min_length=1)]


class GlossaryEntry(Settings):
    """One term.

    Attributes:
        term: The term, unique within the glossary.
        definition: What it means.
        ambiguous: Whether a question using it must be clarified.
        patterns: Regular expressions that find an ambiguous use, ignoring
            case. A qualified use ("fastest lap") should not match.
        options: The readings offered to the user.

    """

    term: Annotated[str, Field(min_length=1)]
    definition: Annotated[str, Field(min_length=1)]
    ambiguous: bool = False
    patterns: tuple[str, ...] = ()
    options: tuple[GlossaryOption, ...] = ()

    @field_validator("patterns")
    @classmethod
    def _check_patterns(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        return _compiled(patterns)

    @model_validator(mode="after")
    def _ambiguity_can_be_resolved(self) -> Self:
        if not self.ambiguous:
            return self
        labels = {option.label.casefold() for option in self.options}
        if not self.patterns or len(labels) < _MIN_OPTIONS or len(labels) != len(self.options):
            raise ValueError(
                f"ambiguous term {self.term!r} needs a pattern and at least two distinct options"
            )
        return self

    def matches(self, question: str) -> bool:
        """Whether ``question`` uses the term in the way the patterns describe."""
        return any(re.search(p, question, re.IGNORECASE | re.DOTALL) for p in self.patterns)


class Glossary(Settings):
    """Every term, and the words that mark a question as being about the sport.

    Attributes:
        terms: Entries in priority order.
        scope_terms: Words of the domain; a plural ``s`` is accepted too.
        unrecorded: Regular expressions, ignoring case, that find a question
            about something no table can hold, such as the future.

    """

    terms: tuple[GlossaryEntry, ...]
    scope_terms: Annotated[tuple[str, ...], Field(min_length=1)]
    unrecorded: tuple[str, ...] = ()

    @field_validator("unrecorded")
    @classmethod
    def _check_unrecorded(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        return _compiled(patterns)

    def asks_for_the_unrecorded(self, question: str) -> bool:
        """Whether ``question`` asks for what no table can hold."""
        return any(re.search(p, question, re.IGNORECASE | re.DOTALL) for p in self.unrecorded)

    def ambiguous_match(self, question: str) -> GlossaryEntry | None:
        """Return the first ambiguous term ``question`` uses, if any."""
        return next(
            (entry for entry in self.terms if entry.ambiguous and entry.matches(question)), None
        )

    def in_scope(self, question: str) -> bool:
        """Whether ``question`` mentions anything the domain is about."""
        words = "|".join(re.escape(term) for term in self.scope_terms)
        return re.search(rf"\b(?:{words})(?:s|es)?\b", question, re.IGNORECASE) is not None

    def definitions(self) -> str:
        """List the unambiguous terms and their definitions, one per line."""
        return "\n".join(
            f"- {entry.term}: {entry.definition}" for entry in self.terms if not entry.ambiguous
        )
