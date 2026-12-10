"""Contract for the reference team standings stream."""

from uuid import UUID

from vane_contracts.streams.common import (
    NonNegativeInt,
    OperationalRecord,
    Points72,
    Position,
)


class TeamStandingV1(OperationalRecord):
    """The source's constructors' championship standing after a round.

    Attributes:
        season_id: Season of the standing.
        round_id: Round after which the standing applies.
        team_id: Team the standing is for.
        points: Accumulated championship points, at most two decimal places.
        position: Championship position, if the source gives one.
        wins: Number of wins so far.

    """

    season_id: UUID
    round_id: UUID
    team_id: UUID
    points: Points72
    position: Position | None
    wins: NonNegativeInt
