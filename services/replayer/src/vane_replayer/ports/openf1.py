"""Port for asking OpenF1 for records."""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol

from vane_replayer.domain.openf1 import Record

type Window = tuple[datetime, datetime]


class OpenF1Error(Exception):
    """OpenF1 could not be asked, or refused to answer."""


class OpenF1Api(Protocol):
    """Reads records from OpenF1."""

    def get(
        self, endpoint: str, params: Mapping[str, object], window: Window | None = None
    ) -> list[Record]:
        """Return the records of ``endpoint`` that match.

        Args:
            endpoint: For example ``car_data``.
            params: Equality filters.
            window: Only records dated from the first moment up to, not
                including, the second.

        Raises:
            OpenF1Error: The request failed for good.

        """
        ...
