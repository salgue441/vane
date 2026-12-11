"""Port for reading objects from an S3-compatible store."""

from collections.abc import Iterator
from typing import Protocol


class ObjectReader(Protocol):
    """Lists and reads objects in one bucket."""

    def list_keys(self, prefix: str) -> Iterator[str]:
        """Yield the keys that start with ``prefix``; none if there are none."""
        ...

    def read(self, key: str) -> bytes:
        """Return the content of the object ``key``."""
        ...
