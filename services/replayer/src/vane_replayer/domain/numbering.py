"""Numbering of laps the dump leaves without a number.

About 2.6% of the laps in the dump have no ``number``; all of them are
qualifying laps, at most one per entry (the entry's best lap). The operational
``laps`` table needs a number that is unique per entry, and no lap may be
dropped, so such a lap is numbered after the entry's highest numbered lap, in
file order.
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import Self

from vane_replayer.domain.parse import parse_optional_int
from vane_replayer.domain.source import SourceLap


class LapNumbering:
    """Assigns a lap number to every lap, numbered or not."""

    def __init__(self, highest: dict[str, int]) -> None:
        """Start from each entry's highest numbered lap, keyed by source entry id."""
        self._next = defaultdict[str, int](int, highest)
        self._assigned: dict[str, int] = {}

    @classmethod
    def from_laps(cls, laps: Iterable[SourceLap]) -> Self:
        """Scan laps once to find each entry's highest numbered lap."""
        highest: dict[str, int] = {}
        for lap in laps:
            number = parse_optional_int(lap.number) or 0
            highest[lap.session_entry_id] = max(highest.get(lap.session_entry_id, 0), number)
        return cls(highest)

    def number_for(self, lap: SourceLap) -> int:
        """Return the lap's own number, or the next free one for the entry.

        The answer for a given lap never changes between calls.
        """
        own = parse_optional_int(lap.number)
        if own is not None:
            return own
        if lap.id not in self._assigned:
            self._next[lap.session_entry_id] += 1
            self._assigned[lap.id] = self._next[lap.session_entry_id]
        return self._assigned[lap.id]
