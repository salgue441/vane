"""Test doubles for code that depends on vane-config ports."""

from collections.abc import Mapping

from vane_config.domain.errors import SourceError


class StubSource:
    """An in-memory settings source whose content can be replaced or broken."""

    def __init__(self, data: object) -> None:
        """Start with the given raw content."""
        self._data = data
        self._failure: str | None = None

    def replace(self, data: object) -> None:
        """Serve new content on the next read."""
        self._data = data
        self._failure = None

    def break_with(self, message: str) -> None:
        """Make the next read fail with a source error."""
        self._failure = message

    def read(self) -> Mapping[str, object]:
        """Return the current content, or raise if the source was broken."""
        if self._failure is not None:
            raise SourceError(self._failure)
        return self._data  # type: ignore[return-value]
