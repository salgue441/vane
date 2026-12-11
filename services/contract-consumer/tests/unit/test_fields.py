from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

import pytest
from pydantic import AwareDatetime, Field

from vane_consumer.domain.fields import FieldKind, FieldSpec, UnsupportedFieldError, field_specs
from vane_contracts.catalog import default_registry
from vane_contracts.domain.base import Contract
from vane_contracts.streams.common import Points62, Position


class Colour(StrEnum):
    RED = "red"


class Everything(Contract):
    ident: UUID
    when: AwareDatetime
    day: date
    amount: Decimal
    colour: Colour
    flag: bool
    count: int
    text: str


def kinds(model: type[Contract]) -> dict[str, FieldKind]:
    return {name: spec.kind for name, spec in field_specs(model).items()}


def test_each_python_type_maps_to_one_kind() -> None:
    assert kinds(Everything) == {
        "ident": FieldKind.UUID,
        "when": FieldKind.DATETIME,
        "day": FieldKind.DATE,
        "amount": FieldKind.DECIMAL,
        "colour": FieldKind.STRING,
        "flag": FieldKind.BOOL,
        "count": FieldKind.INT,
        "text": FieldKind.STRING,
    }


def test_a_plain_datetime_is_a_datetime() -> None:
    class Plain(Contract):
        when: datetime

    assert kinds(Plain) == {"when": FieldKind.DATETIME}


def test_fields_keep_the_declaration_order() -> None:
    assert list(field_specs(Everything)) == list(Everything.model_fields)


def test_required_fields_are_not_nullable() -> None:
    assert field_specs(Everything)["count"] == FieldSpec(FieldKind.INT, nullable=False)


def test_optional_fields_are_nullable() -> None:
    class Optional(Contract):
        day: date | None
        when: AwareDatetime | None

    specs = field_specs(Optional)
    assert specs["day"] == FieldSpec(FieldKind.DATE, nullable=True)
    assert specs["when"] == FieldSpec(FieldKind.DATETIME, nullable=True)


def test_annotated_aliases_and_constraints_are_looked_through() -> None:
    class Aliased(Contract):
        rank: Position
        maybe_rank: Position | None
        inline: Annotated[int, Field(ge=1)] | None
        points: Points62 | None

    assert field_specs(Aliased) == {
        "rank": FieldSpec(FieldKind.INT, nullable=False),
        "maybe_rank": FieldSpec(FieldKind.INT, nullable=True),
        "inline": FieldSpec(FieldKind.INT, nullable=True),
        "points": FieldSpec(FieldKind.DECIMAL, nullable=True),
    }


def test_an_unsupported_type_is_reported_by_field_name() -> None:
    class Odd(Contract):
        blob: bytes

    with pytest.raises(UnsupportedFieldError, match="blob"):
        field_specs(Odd)


def test_every_shipped_contract_is_supported() -> None:
    registry = default_registry()
    for stream in registry.streams():
        assert field_specs(registry.model(stream))
