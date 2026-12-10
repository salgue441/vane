"""Contract for the rounds stream."""

from datetime import date
from uuid import UUID

from vane_contracts.streams.common import OperationalRecord, Position


class RoundV1(OperationalRecord):
    """One race weekend of a season.

    Attributes:
        season_id: Season the round belongs to.
        circuit_id: Circuit hosting the round.
        number: One-based position of the round in the season.
        name: Round name, e.g. the Grand Prix title.
        race_date: Date of the race, if scheduled.
        is_cancelled: Whether the round was cancelled.

    """

    season_id: UUID
    circuit_id: UUID
    number: Position
    name: str
    race_date: date | None
    is_cancelled: bool
