"""Contract for the reference driver standings stream."""

from uuid import UUID

from vane_contracts.streams.common import (
    NonNegativeInt,
    OperationalRecord,
    Points72,
    Position,
)


class DriverStandingV1(OperationalRecord):
    """The source's drivers' championship standing after a round.

    Attributes:
        season_id: Season of the standing.
        round_id: Round after which the standing applies.
        driver_id: Driver the standing is for.
        points: Accumulated championship points, at most two decimal places.
        position: Championship position, if the source gives one.
        wins: Number of wins so far.

    """

    season_id: UUID
    round_id: UUID
    driver_id: UUID
    points: Points72
    position: Position | None
    wins: NonNegativeInt
