"""Ports for the wall clock."""

from typing import Protocol


class Clock(Protocol):
    """A source of monotonic wall-clock time."""

    def monotonic(self) -> float:
        """Return seconds from an arbitrary fixed origin."""
        ...


class Sleeper(Protocol):
    """Something that can wait."""

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds`` of wall-clock time."""
        ...
