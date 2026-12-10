"""Holds the current settings snapshot."""

from collections.abc import Mapping

from pydantic import ValidationError

from vane_config.domain.errors import InvalidSettingsError, SourceError
from vane_config.domain.settings import Settings
from vane_config.ports.source import SettingsSource


class SettingsStore[T: Settings]:
    """Owns the current validated settings snapshot for one service."""

    def __init__(self, model: type[T], source: SettingsSource) -> None:
        """Load the first snapshot.

        Raises:
            InvalidSettingsError: the first load fails, so there is nothing
                to fall back on.

        """
        self._model = model
        self._source = source
        try:
            self._current = self._load()
        except (SourceError, ValidationError) as error:
            raise InvalidSettingsError(str(error)) from error

    def current(self) -> T:
        """Return the snapshot in force. Callers pin it for a unit of work."""
        return self._current

    def _load(self) -> T:
        raw = self._source.read()
        if not isinstance(raw, Mapping):
            raise SourceError(f"settings must be a mapping, got {type(raw).__name__}")
        return self._model.model_validate(raw)
