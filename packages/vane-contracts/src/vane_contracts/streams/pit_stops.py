"""Contract for the pit stops stream."""

from uuid import UUID

from vane_contracts.streams.common import OperationalRecord, Position, PositiveMs


class PitStopV1(OperationalRecord):
    """One pit stop made by a session entry.

    Attributes:
        session_entry_id: Session entry that stopped.
        lap_number: Lap on which the stop happened, if known.
        stop_number: One-based ordinal of the stop for the entry.
        duration_ms: Time spent in the pit lane in milliseconds; never zero.
        local_time: Local wall-clock time of the stop as text, if known.

    """

    session_entry_id: UUID
    lap_number: Position | None
    stop_number: Position
    duration_ms: PositiveMs | None
    local_time: str | None
