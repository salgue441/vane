"""Contracts for the telemetry streams.

Telemetry does not pass through the operational database, so a sample has no
id or bookkeeping columns: it is identified by session, driver and time.
"""

from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from vane_contracts.domain.base import Contract
from vane_contracts.streams.common import Position

type SpeedKph = Annotated[int, Field(ge=0, le=400)]
type Rpm = Annotated[int, Field(ge=0, le=20_000)]
type Gear = Annotated[int, Field(ge=0, le=8)]
# The source reports pedal values slightly above 100, up to 104.
type PedalPct = Annotated[int, Field(ge=0, le=104)]
type DrsCode = Annotated[int, Field(ge=0, le=14)]
type Coordinate = Annotated[int, Field(ge=-1_000_000, le=1_000_000)]


class CarTelemetryV1(Contract):
    """One reading of a car's sensors, about four a second.

    Attributes:
        session_id: Session being driven.
        driver_id: Driver of the car.
        recorded_at: When the reading was taken.
        lap_number: Lap the driver was on; null outside any lap.
        speed_kph: Speed in kilometres per hour.
        rpm: Engine revolutions per minute.
        gear: Gear engaged; 0 is neutral.
        throttle_pct: Throttle application in percent.
        brake_pct: Brake application; the source reports it as off or on.
        drs: The source's DRS status code; 10, 12 and 14 mean the flap is open.

    """

    session_id: UUID
    driver_id: UUID
    recorded_at: AwareDatetime
    lap_number: Position | None
    speed_kph: SpeedKph
    rpm: Rpm
    gear: Gear
    throttle_pct: PedalPct
    brake_pct: PedalPct
    drs: DrsCode


class CarPositionV1(Contract):
    """Where a car was on the circuit at one moment.

    Attributes:
        session_id: Session being driven.
        driver_id: Driver of the car.
        recorded_at: When the position was taken.
        x: East-west coordinate in the source's circuit units.
        y: North-south coordinate.
        z: Height.

    """

    session_id: UUID
    driver_id: UUID
    recorded_at: AwareDatetime
    x: Coordinate
    y: Coordinate
    z: Coordinate
