"""Port for reading raw settings content."""

from collections.abc import Mapping
from typing import Protocol


class SettingsSource(Protocol):
    """Somewhere raw settings can be read from."""

    def read(self) -> Mapping[str, object]:
        """Return the raw settings content.

        Raises:
            SourceError: the source cannot be read or is not a mapping.

        """
        ...
