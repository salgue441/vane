"""Contract for the stints stream."""

from enum import StrEnum
from uuid import UUID

from vane_contracts.streams.common import NonNegativeInt, OperationalRecord, Position


class Compound(StrEnum):
    """Tyre compounds the source names, including its two placeholders."""

    SOFT = "SOFT"
    MEDIUM = "MEDIUM"
    HARD = "HARD"
    INTERMEDIATE = "INTERMEDIATE"
    WET = "WET"
    UNKNOWN = "UNKNOWN"
    TEST_UNKNOWN = "TEST_UNKNOWN"


class StintV1(OperationalRecord):
    """A run of laps by a session entry on one set of tyres.

    Attributes:
        session_entry_id: Session entry that drove the stint.
        stint_number: One-based ordinal of the stint for the entry.
        compound: Tyre compound, if known.
        lap_start: First lap of the stint.
        lap_end: Last lap of the stint; null while the stint is still open.
        tyre_age_at_start: Laps the tyres had done before the stint, if known.

    """

    session_entry_id: UUID
    stint_number: Position
    compound: Compound | None
    lap_start: Position
    lap_end: Position | None
    tyre_age_at_start: NonNegativeInt | None
