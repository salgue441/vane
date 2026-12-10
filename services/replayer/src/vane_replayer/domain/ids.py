"""Stable identifiers derived from source references."""

from uuid import UUID, uuid5

VANE_NAMESPACE = UUID("4b5a5ac7-af89-572f-8833-9fcc31501a66")
"""Fixed namespace for every id Vane derives. Changing it changes every id."""


def derive_id(source_ref: str) -> UUID:
    """Return the UUIDv5 of a source reference under the Vane namespace.

    The same reference always yields the same id, so replays and restarts
    address the same rows.

    Args:
        source_ref: The source's own identifier, for example a Jolpica ``api_id``.

    """
    return uuid5(VANE_NAMESPACE, source_ref)
