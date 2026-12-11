"""Contract for the race control messages stream."""

from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from vane_contracts.streams.common import NonNegativeInt, OperationalRecord, Position

type NonEmptyText = Annotated[str, Field(min_length=1)]


class RaceControlMessageV1(OperationalRecord):
    """One message from race control during a session.

    The categories and flags are free text: race control coins new ones, and
    an unfamiliar message is still a message.

    Attributes:
        session_id: Session the message was sent in.
        recorded_at: When it was sent.
        category: Kind of message, for example ``Flag`` or ``SafetyCar``.
        message: The message itself.
        flag: Flag shown, if the message is about one.
        scope: What the flag applies to: the track, a sector or a driver.
        sector: Marshalling sector, for a sector flag.
        driver_number: Car number, for a message about one car.
        lap_number: Lap the leader was on, if known.

    """

    session_id: UUID
    recorded_at: AwareDatetime
    category: NonEmptyText
    message: NonEmptyText
    flag: str | None
    scope: str | None
    sector: NonNegativeInt | None
    driver_number: NonNegativeInt | None
    lap_number: Position | None
