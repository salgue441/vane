"""Outcomes of validating a payload against a contract."""

from dataclasses import dataclass
from enum import StrEnum

from vane_contracts.domain.base import Contract


class ViolationReason(StrEnum):
    """Why a payload failed validation, from most to least specific.

    ``UNKNOWN_FIELD`` and ``MISSING_FIELD`` mean the shape drifted.
    ``NULL_REFERENCE`` is a ``*_id`` field that is null, ``UNKNOWN_VALUE`` a
    value outside a fixed vocabulary and ``NON_POSITIVE_DURATION`` a ``*_ms``
    field that is zero or negative. ``INVALID_VALUE`` is any other bad value.
    """

    UNKNOWN_STREAM = "unknown_stream"
    UNKNOWN_VERSION = "unknown_version"
    UNKNOWN_FIELD = "unknown_field"
    MISSING_FIELD = "missing_field"
    NULL_REFERENCE = "null_reference"
    UNKNOWN_VALUE = "unknown_value"
    NON_POSITIVE_DURATION = "non_positive_duration"
    INVALID_VALUE = "invalid_value"


@dataclass(frozen=True, slots=True)
class Valid:
    """The payload satisfied the contract and was parsed into a record."""

    stream: str
    version: int
    record: Contract


@dataclass(frozen=True, slots=True)
class Violation:
    """The payload broke the contract.

    Attributes:
        stream: Stream the payload was validated against.
        version: Contract version used, or None when none could be chosen.
        reason: Primary reason for the rejection.
        detail: Offending field paths and error kinds, never input values.
        payload: The rejected payload, untouched, for quarantine.

    """

    stream: str
    version: int | None
    reason: ViolationReason
    detail: str
    payload: object
