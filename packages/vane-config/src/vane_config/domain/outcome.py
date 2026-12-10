"""Results of a settings reload."""

from dataclasses import dataclass

from vane_config.domain.settings import Settings


@dataclass(frozen=True, slots=True)
class Applied[T: Settings]:
    """New settings were valid and are now in force."""

    previous: T
    current: T


@dataclass(frozen=True, slots=True)
class Unchanged:
    """The source held the same settings as the current snapshot."""


@dataclass(frozen=True, slots=True)
class Rejected:
    """The source was unreadable or invalid; the previous snapshot stays."""

    reason: str


type ReloadOutcome[T: Settings] = Applied[T] | Unchanged | Rejected
