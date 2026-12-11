"""Domain rules that no contract can check, because they span several events.

A contract judges one record on its own. That a lap number belongs to one lap
of an entry is a statement about all of them, so the consumer checks it here
and quarantines the offender like any other bad event.

The memory of the rule lives with the process and covers the most recently seen
entries. After a restart it starts empty, so the warehouse applies the same
rule again when it builds Silver; this check exists to catch the offender at the
door and to say so in the dead-letter queue.
"""

from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from vane_consumer.domain.envelope import Op

LAPS_STREAM = "laps"
DEFAULT_MAX_ENTRIES = 20_000
"""Entries remembered; at about sixty laps each this stays well under 200 MB."""


class DomainReason(StrEnum):
    """Why a record that satisfies its contract was still rejected."""

    DUPLICATE_LAP_NUMBER = "duplicate_lap_number"
    OUT_OF_ORDER_LAP_NUMBER = "out_of_order_lap_number"


@dataclass(frozen=True, slots=True)
class RuleViolation:
    """A broken domain rule.

    Attributes:
        reason: Which rule.
        detail: Short explanation that never repeats payload values.

    """

    reason: DomainReason
    detail: str


_DETAIL = {
    DomainReason.DUPLICATE_LAP_NUMBER: "lap_number: another lap of the entry has it",
    DomainReason.OUT_OF_ORDER_LAP_NUMBER: (
        "lap_number: arrives after later laps and another lap of the entry has it"
    ),
}


class LapNumberRule:
    """Each lap number of a session entry belongs to exactly one lap."""

    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES) -> None:
        """Remember the lap numbers of at most ``max_entries`` session entries."""
        self._max_entries = max_entries
        self._claims: OrderedDict[str, dict[int, str]] = OrderedDict()

    def check(self, stream: str, op: Op, record: Mapping[str, object]) -> RuleViolation | None:
        """Judge a contract-valid record, and remember it if it passes.

        The lap that claimed a number first keeps it; delivering or updating
        that lap again is fine, and deleting it frees the number. Records of
        other streams always pass.
        """
        if stream != LAPS_STREAM:
            return None
        lap_id = str(record["id"])
        number = int(str(record["lap_number"]))
        claims = self._entry(str(record["session_entry_id"]))
        if op is Op.DELETE:
            _release(claims, lap_id)
            return None
        holder = claims.get(number)
        if holder is not None and holder != lap_id:
            late = number < max(claims)
            reason = (
                DomainReason.OUT_OF_ORDER_LAP_NUMBER if late else DomainReason.DUPLICATE_LAP_NUMBER
            )
            return RuleViolation(reason, _DETAIL[reason])
        _release(claims, lap_id)
        claims[number] = lap_id
        return None

    def _entry(self, entry_id: str) -> dict[int, str]:
        claims = self._claims.setdefault(entry_id, {})
        self._claims.move_to_end(entry_id)
        if len(self._claims) > self._max_entries:
            self._claims.popitem(last=False)
        return claims


def _release(claims: dict[int, str], lap_id: str) -> None:
    for number in [n for n, holder in claims.items() if holder == lap_id]:
        del claims[number]
