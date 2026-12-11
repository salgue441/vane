"""Contract for the weather samples stream."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BeforeValidator, Field

from vane_contracts.streams.common import OperationalRecord, exact_decimal

type Reading = Annotated[
    Decimal, BeforeValidator(exact_decimal), Field(max_digits=7, decimal_places=2)
]
type Degrees = Annotated[int, Field(ge=0, le=360)]


class WeatherSampleV1(OperationalRecord):
    """Conditions at the circuit at one moment of a session.

    Attributes:
        session_id: Session the sample belongs to.
        recorded_at: When it was measured.
        air_temperature_c: Air temperature in degrees Celsius.
        track_temperature_c: Track surface temperature in degrees Celsius.
        humidity_pct: Relative humidity in percent.
        pressure_mbar: Air pressure in millibar.
        rainfall: Whether it was raining.
        wind_direction_deg: Direction the wind came from, in degrees.
        wind_speed_mps: Wind speed in metres per second.

    """

    session_id: UUID
    recorded_at: AwareDatetime
    air_temperature_c: Reading | None
    track_temperature_c: Reading | None
    humidity_pct: Reading | None
    pressure_mbar: Reading | None
    rainfall: bool
    wind_direction_deg: Degrees | None
    wind_speed_mps: Reading | None
