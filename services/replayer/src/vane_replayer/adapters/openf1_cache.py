"""The cache of downloaded sessions, as compressed JSON files.

``<root>/<session key>/<name>.json.gz``, plus ``meta.json`` once the session is
complete. Every file is written beside its target and renamed into place, so it
is either absent or whole.
"""

import gzip
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from vane_replayer.domain.openf1 import Record
from vane_replayer.domain.recording import RecordingMeta

_META = "meta.json"


class FileRecordingCache:
    """Recordings under one directory."""

    def __init__(self, root: Path) -> None:
        """Keep recordings under ``root``, created when first written to."""
        self._root = root

    def has(self, session_key: int, name: str) -> bool:
        """Whether the named records were saved."""
        return self._path(session_key, name).is_file()

    def write(self, session_key: int, name: str, records: Sequence[Record]) -> None:
        """Save records, replacing any earlier ones."""
        body = gzip.compress(json.dumps(list(records)).encode(), compresslevel=6)
        _replace(self._path(session_key, name), body)

    def read(self, session_key: int, name: str) -> list[Record]:
        """Return saved records.

        Raises:
            FileNotFoundError: Nothing was saved under that name.

        """
        records: list[Record] = json.loads(
            gzip.decompress(self._path(session_key, name).read_bytes())
        )
        return records

    def finish(self, meta: RecordingMeta) -> None:
        """Write the session's ``meta.json``."""
        _replace(self._root / str(meta.session_key) / _META, json.dumps(asdict(meta)).encode())

    def finished(self) -> list[RecordingMeta]:
        """Return the sessions that have a ``meta.json``, by session key."""
        found = sorted(self._root.glob(f"*/{_META}"))
        return [RecordingMeta(**json.loads(path.read_bytes())) for path in found]

    def _path(self, session_key: int, name: str) -> Path:
        return self._root / str(session_key) / f"{name}.json.gz"


def _replace(target: Path, body: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f".{target.name}.partial")
    partial.write_bytes(body)
    partial.replace(target)
