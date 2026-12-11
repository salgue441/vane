"""Ports of the dead-letter replay."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol

from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.dlq import DlqRecord


class DlqArchive(Protocol):
    """The stored dead letters. Reading is all anyone may do with them."""

    def keys(self) -> Iterable[str]:
        """Return the key of every dead-letter object."""
        ...

    def read(self, key: str) -> Sequence[DlqRecord]:
        """Return the records of one object."""
        ...


class ReplayLanding(Protocol):
    """Writes recovered rows to Bronze under keys the replay chooses."""

    def exists(self, key: str) -> bool:
        """Whether an object is already there."""
        ...

    def write(self, key: str, batch: BronzeBatch) -> None:
        """Durably write ``batch`` as the object ``key``."""
        ...


class LapHistory(Protocol):
    """The laps already in Bronze, so a recovered lap cannot take a used number."""

    def laps(self) -> Iterable[tuple[str, Mapping[str, object]]]:
        """Yield ``(op, record)`` of every lap event, oldest first."""
        ...
