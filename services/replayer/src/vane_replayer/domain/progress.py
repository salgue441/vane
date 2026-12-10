"""Where a live replay stopped."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Progress:
    """The replay position: a session and how many of its events are applied.

    Attributes:
        session_ref: Source reference of the session being replayed.
        events_done: Events of that session already applied.
        complete: Whether every event of the session has been applied.

    """

    session_ref: str
    events_done: int
    complete: bool
