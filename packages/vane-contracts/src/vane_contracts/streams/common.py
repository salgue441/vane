"""Building blocks shared by every operational stream contract."""

from decimal import Decimal, InvalidOperation
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BeforeValidator, Field

from vane_contracts.domain.base import Contract

type Position = Annotated[int, Field(ge=1)]
type PositiveMs = Annotated[int, Field(gt=0)]
type NonNegativeInt = Annotated[int, Field(ge=0)]


def _exact_decimal(value: object) -> object:
    """Turn a JSON string into a Decimal and refuse floats.

    Strict validation needs a real Decimal once a validator has run, and a
    JSON float must never reach a Decimal through binary floating point.
    """
    if isinstance(value, float):
        msg = "decimals must be sent as strings, not floats"
        raise ValueError(msg)
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as error:
            msg = "not a decimal number"
            raise ValueError(msg) from error
    return value


type Points62 = Annotated[
    Decimal,
    BeforeValidator(_exact_decimal),
    Field(ge=0, max_digits=6, decimal_places=2),
]
type Points72 = Annotated[
    Decimal,
    BeforeValidator(_exact_decimal),
    Field(ge=0, max_digits=7, decimal_places=2),
]


class OperationalRecord(Contract):
    """The four columns every operational table carries.

    Attributes:
        id: Unique record identifier.
        source_ref: Identifier of the record in the upstream source; never empty.
        created_at: When the record was first written.
        updated_at: When the record was last changed.

    """

    id: UUID
    source_ref: Annotated[str, Field(min_length=1)]
    created_at: AwareDatetime
    updated_at: AwareDatetime
