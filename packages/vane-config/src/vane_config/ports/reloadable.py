"""Port for anything that can be asked to reload."""

from typing import Protocol


class Reloadable(Protocol):
    """Something a reload trigger can poke. The result is the callee's concern."""

    def reload(self) -> object:
        """Re-read settings and apply them if valid."""
        ...
