"""Contract for the seasons stream."""

from typing import Annotated

from pydantic import Field

from vane_contracts.streams.common import OperationalRecord


class SeasonV1(OperationalRecord):
    """A championship season.

    Attributes:
        year: Calendar year of the season, between 1950 and 2100.

    """

    year: Annotated[int, Field(ge=1950, le=2100)]
