"""Settings source backed by a YAML file."""

from collections.abc import Mapping
from pathlib import Path

import yaml

from vane_config.domain.errors import SourceError


class YamlFileSource:
    """Reads settings from one YAML document on disk."""

    def __init__(self, path: Path) -> None:
        """Remember the file to read; nothing is opened until ``read``."""
        self._path = path

    def read(self) -> Mapping[str, object]:
        """Parse the file and return its top-level mapping.

        Raises:
            SourceError: the file is missing, unreadable, not valid YAML, or
                its top level is not a mapping.

        """
        try:
            document = yaml.safe_load(self._path.read_text(encoding="utf-8"))
        except OSError as error:
            raise SourceError(f"cannot read {self._path}: {error.strerror}") from error
        except yaml.YAMLError as error:
            raise SourceError(f"{self._path} is not valid YAML") from error
        if not isinstance(document, Mapping):
            raise SourceError(f"{self._path} must contain a mapping, got {type(document).__name__}")
        return document
