"""Contract for the teams stream."""

from vane_contracts.streams.common import OperationalRecord


class TeamV1(OperationalRecord):
    """A constructor entering cars in the championship.

    Attributes:
        reference: Stable human-readable reference, e.g. ``mclaren``.
        name: Team name.
        nationality: Nationality, if known.

    """

    reference: str
    name: str
    nationality: str | None
