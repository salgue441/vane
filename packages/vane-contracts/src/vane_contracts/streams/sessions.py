"""Contract for the sessions stream."""

from enum import StrEnum
from uuid import UUID

from pydantic import AwareDatetime

from vane_contracts.streams.common import NonNegativeInt, OperationalRecord, Position


class SessionType(StrEnum):
    """Kinds of session held during a round."""

    R = "R"
    SR = "SR"
    Q1 = "Q1"
    Q2 = "Q2"
    Q3 = "Q3"
    QB = "QB"
    QA = "QA"
    QO = "QO"
    SQ1 = "SQ1"
    SQ2 = "SQ2"
    SQ3 = "SQ3"
    FP1 = "FP1"
    FP2 = "FP2"
    FP3 = "FP3"


class SessionStatus(StrEnum):
    """Lifecycle state of a session."""

    SCHEDULED = "scheduled"
    LIVE = "live"
    FINISHED = "finished"


class SessionV1(OperationalRecord):
    """One session (race, qualifying part or practice) of a round.

    Attributes:
        round_id: Round the session belongs to.
        type: Kind of session.
        number: One-based ordinal of the session; zero when the source never
            numbered it, as for cancelled sessions.
        starts_at: Scheduled start, if known.
        scheduled_laps: Scheduled distance in laps, if known.
        status: Lifecycle state.

    """

    round_id: UUID
    type: SessionType
    number: NonNegativeInt
    starts_at: AwareDatetime | None
    scheduled_laps: Position | None
    status: SessionStatus
