"""Port for the local cache of downloaded sessions."""

from collections.abc import Sequence
from typing import Protocol

from vane_replayer.domain.openf1 import Record
from vane_replayer.domain.recording import RecordingMeta


class RecordingCache(Protocol):
    """Keeps downloaded records per session."""

    def has(self, session_key: int, name: str) -> bool:
        """Whether the named records were saved completely."""
        ...

    def write(self, session_key: int, name: str, records: Sequence[Record]) -> None:
        """Save records, all or nothing."""
        ...

    def read(self, session_key: int, name: str) -> list[Record]:
        """Return saved records."""
        ...

    def finish(self, meta: RecordingMeta) -> None:
        """Mark a session as completely downloaded."""
        ...

    def finished(self) -> list[RecordingMeta]:
        """Return every completely downloaded session."""
        ...
