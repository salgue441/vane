"""Contract for the session entries stream."""

from enum import StrEnum
from uuid import UUID

from vane_contracts.streams.common import (
    NonNegativeInt,
    OperationalRecord,
    Points62,
    Position,
    PositiveMs,
)


class EntryStatus(StrEnum):
    """How a driver's session ended."""

    FINISHED = "finished"
    LAPPED = "lapped"
    ACCIDENT = "accident"
    RETIRED = "retired"
    DISQUALIFIED = "disqualified"
    DID_NOT_START = "did_not_start"
    DID_NOT_QUALIFY = "did_not_qualify"
    DID_NOT_PREQUALIFY = "did_not_prequalify"


class SessionEntryV1(OperationalRecord):
    """One driver's participation and classification in a session.

    Attributes:
        session_id: Session entered.
        driver_id: Driver who entered.
        team_id: Team the driver represented.
        car_number: Car number used, if known; zero is a number that has been raced.
        grid: Starting grid slot; zero means a pit-lane start.
        position: Final classified position, if any.
        is_classified: Whether the driver was classified, if known.
        status: How the session ended, if known.
        points: Championship points scored, at most two decimal places.
        time_ms: Total race time in milliseconds, if recorded.
        laps_completed: Number of laps completed, if known.
        fastest_lap_rank: Rank of the driver's fastest lap, if known.
        is_final: Whether the classification is final.

    """

    session_id: UUID
    driver_id: UUID
    team_id: UUID
    car_number: NonNegativeInt | None
    grid: NonNegativeInt | None
    position: Position | None
    is_classified: bool | None
    status: EntryStatus | None
    points: Points62 | None
    time_ms: PositiveMs | None
    laps_completed: NonNegativeInt | None
    fastest_lap_rank: Position | None
    is_final: bool
