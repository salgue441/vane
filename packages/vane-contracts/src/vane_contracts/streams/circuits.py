"""Contract for the circuits stream."""

from vane_contracts.streams.common import OperationalRecord


class CircuitV1(OperationalRecord):
    """A race circuit.

    Attributes:
        reference: Stable human-readable reference, e.g. ``silverstone``.
        name: Official circuit name.
        locality: Town or city, if known.
        country: Country name, if known.
        country_code: Country code, if known.

    """

    reference: str
    name: str
    locality: str | None
    country: str | None
    country_code: str | None
