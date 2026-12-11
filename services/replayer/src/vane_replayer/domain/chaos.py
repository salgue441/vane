"""Fault injection: the dirt a real source system produces, on demand.

A row fault never alters a real row. It adds a *ghost* row next to it, with an
id of its own, carrying the bad value. The operational state of the real data is
therefore the same with and without chaos, and the data downstream stays
complete once the ghosts have been quarantined.

Every decision is a hash of the seed and what it is deciding about, so there is
no random generator whose state a restart could lose: a replay that resumes, or
runs again, injects exactly the same faults into the same rows.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from enum import StrEnum
from hashlib import blake2b
from typing import Annotated, Any, cast

from pydantic import Field

from vane_config.domain.settings import Settings
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.rows import LapRow, Row, SessionEntryRow
from vane_replayer.domain.tables import Table

DRIFT_COLUMN = "chaos_drift"
"""Column that schema drift adds to a table and later drops again."""

UNKNOWN_STATUS = "chaos_unknown"
"""Result status that is in no vocabulary."""

_EVEN_ODDS = 0.5

type Rate = Annotated[float, Field(ge=0, le=1)]


class Fault(StrEnum):
    """The faults that corrupt rows."""

    NON_POSITIVE_LAP_TIME = "non_positive_lap_time"
    NULL_REFERENCE = "null_reference"
    UNKNOWN_STATUS = "unknown_status"
    LAP_NUMBER = "lap_number"


class SchemaDriftSettings(Settings):
    """When a column appears on a table, and for how long.

    Attributes:
        rate: Chance that a drift starts at any one replay event.
        table: Table that gains the column.
        duration_events: Replay events a drift lasts. A new start during a
            drift extends it.

    """

    rate: Rate = 0.0
    table: Table = Table.PIT_STOPS
    duration_events: Annotated[int, Field(gt=0)] = 200


class ChaosSettings(Settings):
    """The ``chaos`` section of the replayer settings. Every rate defaults to zero.

    Attributes:
        seed: Selects which rows are hit.
        non_positive_lap_time_rate: Share of laps followed by a ghost lap with
            a zero or negative time.
        null_reference_rate: Share of session entries followed by a ghost
            entry without a driver or without a session.
        unknown_status_rate: Share of session entries followed by a ghost
            entry with a result status that does not exist.
        lap_number_rate: Share of laps followed by a ghost lap that claims the
            same lap number, or an earlier one, of the same entry.
        schema_drift: The column that comes and goes.

    """

    seed: int = 0
    non_positive_lap_time_rate: Rate = 0.0
    null_reference_rate: Rate = 0.0
    unknown_status_rate: Rate = 0.0
    lap_number_rate: Rate = 0.0
    schema_drift: SchemaDriftSettings = Field(default_factory=SchemaDriftSettings)


def _draw(seed: int, *key: object) -> float:
    """Return a number in ``[0, 1)`` that depends only on its arguments."""
    text = ":".join(str(part) for part in (seed, *key))
    digest = blake2b(text.encode(), digest_size=8).digest()
    return int.from_bytes(digest) / 2**64


def _coin(seed: int, *key: object) -> bool:
    return _draw(seed, *key) < _EVEN_ODDS


def _ghost(row: Row, fault: Fault, **changes: object) -> Row:
    ref = f"chaos:{fault.value}:{row.source_ref}"
    return cast("Row", replace(cast("Any", row), id=derive_id(ref), source_ref=ref, **changes))


def _non_positive_lap_time(row: LapRow, seed: int) -> Row:
    negative = -(row.lap_time_ms or 1)
    value = 0 if _coin(seed, "sign", row.source_ref) else negative
    return _ghost(row, Fault.NON_POSITIVE_LAP_TIME, lap_time_ms=value)


def _lap_number(row: LapRow, seed: int) -> Row:
    number = row.lap_number
    if number > 1 and _coin(seed, "late", row.source_ref):
        number = 1 + int(_draw(seed, "which", row.source_ref) * (number - 1))
    return _ghost(row, Fault.LAP_NUMBER, lap_number=number)


def _null_reference(row: SessionEntryRow, seed: int) -> Row:
    field = "driver_id" if _coin(seed, "reference", row.source_ref) else "session_id"
    return _ghost(row, Fault.NULL_REFERENCE, **{field: None})


def _unknown_status(row: SessionEntryRow, _seed: int) -> Row:
    return _ghost(row, Fault.UNKNOWN_STATUS, status=UNKNOWN_STATUS)


_FAULTS: Mapping[type, Mapping[Fault, Callable[[Any, int], Row]]] = {
    LapRow: {
        Fault.NON_POSITIVE_LAP_TIME: _non_positive_lap_time,
        Fault.LAP_NUMBER: _lap_number,
    },
    SessionEntryRow: {
        Fault.NULL_REFERENCE: _null_reference,
        Fault.UNKNOWN_STATUS: _unknown_status,
    },
}


def ghost_rows(row: Row, chaos: ChaosSettings) -> list[tuple[Fault, Row]]:
    """Return the faulty rows to write after ``row``, usually none."""
    found: list[tuple[Fault, Row]] = []
    for fault, build in _FAULTS.get(type(row), {}).items():
        rate: float = getattr(chaos, f"{fault.value}_rate")
        if _draw(chaos.seed, fault.value, row.source_ref) < rate:
            found.append((fault, build(row, chaos.seed)))
    return found


def drift_target(chaos: ChaosSettings, session_ref: str, event_index: int) -> Table | None:
    """Return the table that has the extra column at this point of the replay, if any."""
    drift = chaos.schema_drift
    if drift.rate <= 0:
        return None
    first = max(0, event_index - drift.duration_events + 1)
    started = any(
        _draw(chaos.seed, "drift", session_ref, index) < drift.rate
        for index in range(event_index, first - 1, -1)
    )
    return drift.table if started else None
