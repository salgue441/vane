"""Building blocks shared by every operational stream contract."""

from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field

from vane_contracts.domain.base import Contract

type Position = Annotated[int, Field(ge=1)]
type PositiveMs = Annotated[int, Field(gt=0)]
type NonNegativeInt = Annotated[int, Field(ge=0)]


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
