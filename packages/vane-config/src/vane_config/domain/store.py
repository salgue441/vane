"""Holds the current settings snapshot and swaps it on reload."""

import logging
import threading
from collections.abc import Mapping

from pydantic import ValidationError

from vane_config.domain.errors import InvalidSettingsError, SourceError
from vane_config.domain.outcome import Applied, Rejected, ReloadOutcome, Unchanged
from vane_config.domain.settings import Settings
from vane_config.ports.source import SettingsSource

logger = logging.getLogger(__name__)


class SettingsStore[T: Settings]:
    """Owns the current validated settings snapshot for one service.

    Snapshots are immutable and replaced whole, so a reader that keeps the
    value returned by ``current()`` works with consistent settings for as
    long as it holds it.
    """

    def __init__(self, model: type[T], source: SettingsSource) -> None:
        """Load the first snapshot.

        Raises:
            InvalidSettingsError: the first load fails, so there is nothing
                to fall back on.

        """
        self._model = model
        self._source = source
        self._lock = threading.Lock()
        self._rejections = 0
        try:
            self._current = self._load()
        except (SourceError, ValidationError) as error:
            raise InvalidSettingsError(str(error)) from error

    def current(self) -> T:
        """Return the snapshot in force. Callers pin it for a unit of work."""
        return self._current

    @property
    def rejections(self) -> int:
        """Number of reloads rejected since the store was created."""
        return self._rejections

    def reload(self) -> ReloadOutcome[T]:
        """Read the source again and swap the snapshot if it is valid and new."""
        with self._lock:
            try:
                candidate = self._load()
            except (SourceError, ValidationError) as error:
                self._rejections += 1
                logger.warning("settings reload rejected: %s", error)
                return Rejected(reason=str(error))
            previous = self._current
            if candidate == previous:
                return Unchanged()
            self._current = candidate
        logger.info("settings reloaded")
        return Applied(previous=previous, current=candidate)

    def _load(self) -> T:
        raw = self._source.read()
        if not isinstance(raw, Mapping):
            raise SourceError(f"settings must be a mapping, got {type(raw).__name__}")
        return self._model.model_validate(raw)
