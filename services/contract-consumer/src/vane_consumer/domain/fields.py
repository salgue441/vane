"""Classifies contract fields by the kind of value they hold.

The normaliser and the Parquet schema both need to know how a contract field
is typed. They derive it here, once, from the contract model itself, so no
table knowledge is duplicated in the consumer.
"""

import types
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Annotated, Any, TypeAliasType, Union, get_args, get_origin
from uuid import UUID

from pydantic import AwareDatetime, BaseModel


class FieldKind(StrEnum):
    """The value kinds a contract field can hold."""

    UUID = "uuid"
    DATETIME = "datetime"
    DATE = "date"
    DECIMAL = "decimal"
    STRING = "string"
    BOOL = "bool"
    INT = "int"


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """A field's kind and whether it may be null."""

    kind: FieldKind
    nullable: bool


class UnsupportedFieldError(TypeError):
    """A contract field has a type the consumer cannot land."""


_NONE = type(None)


def field_specs(model: type[BaseModel]) -> dict[str, FieldSpec]:
    """Describe every field of a contract, in declaration order.

    Raises:
        UnsupportedFieldError: A field has a type with no known kind.

    """
    return {name: _spec(name, field.annotation) for name, field in model.model_fields.items()}


def _spec(name: str, annotation: object) -> FieldSpec:
    inner, nullable = _unwrap(annotation)
    kind = _kind(inner)
    if kind is None:
        msg = f"field {name!r} has unsupported type {annotation!r}"
        raise UnsupportedFieldError(msg)
    return FieldSpec(kind, nullable)


def _unwrap(annotation: object) -> tuple[object, bool]:
    current: object = annotation
    nullable = False
    while True:
        if isinstance(current, TypeAliasType):
            current = current.__value__
        elif get_origin(current) is Annotated:
            current = get_args(current)[0]
        elif get_origin(current) in (Union, types.UnionType):
            members = [m for m in get_args(current) if m is not _NONE]
            nullable = nullable or len(members) != len(get_args(current))
            if len(members) != 1:
                return current, nullable
            current = members[0]
        else:
            return current, nullable


_KINDS: tuple[tuple[type[Any], FieldKind], ...] = (
    (bool, FieldKind.BOOL),
    (int, FieldKind.INT),
    (UUID, FieldKind.UUID),
    (datetime, FieldKind.DATETIME),
    (AwareDatetime, FieldKind.DATETIME),
    (date, FieldKind.DATE),
    (Decimal, FieldKind.DECIMAL),
    (Enum, FieldKind.STRING),
    (str, FieldKind.STRING),
)


def _kind(annotation: object) -> FieldKind | None:
    if not isinstance(annotation, type):
        return None
    for python_type, kind in _KINDS:
        if issubclass(annotation, python_type):
            return kind
    return None
