"""Coerces Debezium value encodings into the JSON forms contracts accept.

Which fields need coercion is read from the contract models, never hard
coded, so a new date column is handled the moment its contract declares it.
"""

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from vane_consumer.domain.fields import FieldKind, field_specs
from vane_contracts.domain.registry import ContractRegistry

_EPOCH = date(1970, 1, 1)


class Normaliser:
    """Converts a decoded row image into a contract-ready payload."""

    def __init__(self, date_fields: Mapping[str, frozenset[str]]) -> None:
        """Create a normaliser from the date fields of each stream."""
        self._date_fields = dict(date_fields)

    @classmethod
    def from_registry(cls, registry: ContractRegistry) -> "Normaliser":
        """Build a normaliser from the latest contract of every stream."""
        return cls(
            {
                stream: frozenset(
                    name
                    for name, spec in field_specs(registry.model(stream)).items()
                    if spec.kind is FieldKind.DATE
                )
                for stream in registry.streams()
            }
        )

    def date_fields(self, stream: str) -> frozenset[str]:
        """Return the names of the date fields of a stream."""
        return self._date_fields.get(stream, frozenset())

    def normalise(self, stream: str, record: Mapping[str, Any]) -> dict[str, Any]:
        """Return a copy of ``record`` with epoch-day dates as ISO date strings.

        Values that are not integer day counts are left untouched, so the
        contract rejects them instead of this class hiding them.
        """
        dates = self.date_fields(stream)
        return {
            name: _iso_date(value) if name in dates else value for name, value in record.items()
        }


def _iso_date(value: object) -> object:
    if not isinstance(value, int) or isinstance(value, bool):
        return value
    try:
        return (_EPOCH + timedelta(days=value)).isoformat()
    except OverflowError:
        return value
