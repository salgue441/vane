"""A downloaded session: what the cache knows about it."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RecordingMeta:
    """A completely downloaded session.

    Attributes:
        session_ref: Source reference of our session.
        session_key: OpenF1's key of the session.
        chunks: Time windows the telemetry was downloaded in; the cache holds
            ``car_data-<n>`` and ``location-<n>`` for each, in time order.

    """

    session_ref: str
    session_key: int
    chunks: int


def chunk_name(endpoint: str, index: int) -> str:
    """Name the cached records of one telemetry window."""
    return f"{endpoint}-{index:03d}"
