"""Contract for the laps stream."""

from uuid import UUID

from vane_contracts.streams.common import OperationalRecord, Position, PositiveMs


class LapV1(OperationalRecord):
    """One lap driven by a session entry.

    Attributes:
        session_entry_id: Session entry that drove the lap.
        lap_number: One-based lap number within the session.
        position: Running position at the end of the lap, if known.
        lap_time_ms: Lap time in milliseconds, if recorded; never zero.
        is_deleted: Whether the lap time was deleted by the stewards.

    """

    session_entry_id: UUID
    lap_number: Position
    position: Position | None
    lap_time_ms: PositiveMs | None
    is_deleted: bool
