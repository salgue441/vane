"""Events a replay applies to the operational store, in simulated time."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from vane_replayer.domain.rows import Row
from vane_replayer.domain.tables import Table

type Scalar = str | int | bool | Decimal | date | datetime | UUID | None


@dataclass(frozen=True, slots=True)
class Upsert:
    """Insert a row, or overwrite the row with the same id."""

    at_ms: int
    row: Row


@dataclass(frozen=True, slots=True)
class Update:
    """Change some columns of an existing row."""

    at_ms: int
    table: Table
    row_id: UUID
    changes: Mapping[str, Scalar]


type Event = Upsert | Update
