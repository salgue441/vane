"""Health record stored as ``health.json`` in the snapshot directory."""

import json
import logging
from pathlib import Path

from vane_runner.adapters.atomic import atomic_write_text
from vane_runner.domain.health import Health, health_from_json, health_to_json
from vane_runner.snapshots import HEALTH_NAME

logger = logging.getLogger(__name__)


class JsonHealthStore:
    """Reads and atomically replaces ``health.json``."""

    def __init__(self, directory: Path) -> None:
        """Keep the file in ``directory``, which is created on first write."""
        self._path = directory / HEALTH_NAME

    def read(self) -> Health | None:
        """Return the stored record; ``None`` if the file is missing or unreadable."""
        try:
            return health_from_json(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("ignoring unreadable %s", self._path, exc_info=True)
            return None

    def write(self, health: Health) -> None:
        """Replace the file atomically."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self._path, json.dumps(health_to_json(health), indent=2) + "\n")
