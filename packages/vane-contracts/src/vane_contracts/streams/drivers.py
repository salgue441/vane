"""Contract for the drivers stream."""

from datetime import date
from typing import Annotated

from pydantic import Field

from vane_contracts.streams.common import OperationalRecord


class DriverV1(OperationalRecord):
    """A racing driver.

    Attributes:
        reference: Stable human-readable reference, e.g. ``hamilton``.
        forename: Given name.
        surname: Family name.
        abbreviation: Three-letter abbreviation, if known.
        nationality: Nationality, if known.
        permanent_number: Career car number, if the driver has one.
        date_of_birth: Date of birth, if known.

    """

    reference: str
    forename: str
    surname: str
    abbreviation: str | None
    nationality: str | None
    permanent_number: Annotated[int, Field(ge=1)] | None
    date_of_birth: date | None
