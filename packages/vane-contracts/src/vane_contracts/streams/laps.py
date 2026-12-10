"""Contract for the laps stream."""

from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from vane_contracts.domain.base import Contract

type PositiveInt = Annotated[int, Field(gt=0)]


class LapV1(Contract):
    """One completed lap by a driver in a session.

    Attributes:
        id: Unique lap identifier.
        session_id: Session the lap belongs to.
        driver_id: Driver who drove the lap.
        lap_number: One-based lap number within the session.
        lap_time_ms: Total lap time in milliseconds.
        sector1_ms: First sector time in milliseconds, if known.
        sector2_ms: Second sector time in milliseconds, if known.
        sector3_ms: Third sector time in milliseconds, if known.
        position: Running position at the end of the lap, if known.
        created_at: When the record was first written.
        updated_at: When the record was last changed.

    """

    id: UUID
    session_id: UUID
    driver_id: UUID
    lap_number: Annotated[int, Field(ge=1)]
    lap_time_ms: PositiveInt
    sector1_ms: PositiveInt | None
    sector2_ms: PositiveInt | None
    sector3_ms: PositiveInt | None
    position: Annotated[int, Field(ge=1)] | None
    created_at: AwareDatetime
    updated_at: AwareDatetime
