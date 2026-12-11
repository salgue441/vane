"""Port for cooperative shutdown."""

from typing import Protocol


class Shutdown(Protocol):
    """A stop request that can also be waited on."""

    @property
    def requested(self) -> bool:
        """Whether a stop has been requested."""
        ...

    def wait(self, timeout: float) -> bool:
        """Block for up to ``timeout`` seconds or until a stop is requested.

        Returns:
            ``True`` if a stop has been requested.

        """
        ...
