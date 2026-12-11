"""OpenF1 records, and how they line up with our sessions, drivers and laps.

OpenF1 names a session by its own key and a driver by car number. A session is
matched to ours by kind and date, a driver by the car number of our session
entry. Its records are read as plain mappings: only the fields used here are
looked at, and an unusable value reads as missing.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise

from vane_replayer.domain.rows import SessionEntryRow, SessionRow, SessionType

type Record = Mapping[str, object]

SESSION_NAMES: Mapping[SessionType, str] = {SessionType.R: "Race", SessionType.SR: "Sprint"}
MATCH_TOLERANCE = timedelta(hours=36)
"""How far apart the two sources' start times of one session may be."""
DEFAULT_LAP = timedelta(seconds=120)
"""Length assumed for a driver's last lap when the source has no duration."""


def parse_time(value: object) -> datetime | None:
    """Read an ISO 8601 time, taking one without a zone as UTC."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def whole_number(value: object) -> int | None:
    """Return ``value`` if it is an integer."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True, slots=True)
class ApiSession:
    """A session as OpenF1 lists it."""

    session_key: int
    name: str
    starts_at: datetime
    cancelled: bool


def parse_sessions(records: Iterable[Record]) -> list[ApiSession]:
    """Read a session listing, skipping entries without a key or start time."""
    sessions = []
    for record in records:
        key = whole_number(record.get("session_key"))
        starts_at = parse_time(record.get("date_start"))
        if key is not None and starts_at is not None:
            name = str(record.get("session_name"))
            sessions.append(ApiSession(key, name, starts_at, record.get("is_cancelled") is True))
    return sessions


def match_session(session: SessionRow, candidates: Sequence[ApiSession]) -> ApiSession | None:
    """Return the OpenF1 session that is ``session``: same kind, closest start.

    Only races and sprints are matched. Nothing further apart than
    ``MATCH_TOLERANCE`` counts.
    """
    name = SESSION_NAMES.get(session.type)
    starts_at = session.starts_at
    if name is None or starts_at is None:
        return None
    near = [
        c
        for c in candidates
        if c.name == name and not c.cancelled and abs(c.starts_at - starts_at) <= MATCH_TOLERANCE
    ]
    return min(near, key=lambda c: abs(c.starts_at - starts_at), default=None)


def entries_by_number(entries: Iterable[SessionEntryRow]) -> dict[int, SessionEntryRow]:
    """Index a session's entries by car number, which is OpenF1's driver number."""
    return {entry.car_number: entry for entry in entries if entry.car_number is not None}


@dataclass(frozen=True, slots=True)
class LapWindow:
    """When a driver was on one lap: from ``start`` up to, not including, ``end``."""

    number: int
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class LapTimes:
    """The laps of a session on the source's clock.

    Attributes:
        race_start: When the first lap began.
        race_end: When the last lap of the last car ended.
        windows: Each driver's laps, in start order.

    """

    race_start: datetime
    race_end: datetime
    windows: Mapping[int, tuple[LapWindow, ...]]

    def lap_at(self, driver_number: int, moment: datetime) -> int | None:
        """Return the lap the driver was on at ``moment``, if any."""
        laps = self.windows.get(driver_number, ())
        index = bisect_right(laps, moment, key=lambda w: w.start) - 1
        if index < 0 or moment >= laps[index].end:
            return None
        return laps[index].number

    def start_of(self, driver_number: int, lap_number: int) -> datetime | None:
        """Return when the driver's lap began, if known."""
        window = self._window(driver_number, lap_number)
        return window.start if window else None

    def end_of(self, driver_number: int, lap_number: int) -> datetime | None:
        """Return when the driver's lap ended, if known."""
        window = self._window(driver_number, lap_number)
        return window.end if window else None

    def offset_ms(self, moment: datetime) -> int:
        """Return how long after the start of the race ``moment`` was."""
        return round((moment - self.race_start).total_seconds() * 1000)

    def _window(self, driver_number: int, lap_number: int) -> LapWindow | None:
        laps = self.windows.get(driver_number, ())
        return next((w for w in laps if w.number == lap_number), None)


def _windows(laps: list[tuple[datetime, int, object]]) -> tuple[LapWindow, ...]:
    """Close each lap where the next begins; the last one after its duration."""
    laps.sort(key=lambda lap: lap[0])
    windows = [
        LapWindow(number, start, following[0]) for (start, number, _), following in pairwise(laps)
    ]
    start, number, duration = laps[-1]
    length = timedelta(seconds=duration) if isinstance(duration, int | float) else DEFAULT_LAP
    return (*windows, LapWindow(number, start, start + length))


def lap_times(records: Iterable[Record]) -> LapTimes | None:
    """Build the lap windows from OpenF1's lap records.

    Returns:
        The windows, or None when no lap has a start time.

    """
    by_driver: dict[int, list[tuple[datetime, int, object]]] = defaultdict(list)
    for record in records:
        driver = whole_number(record.get("driver_number"))
        number = whole_number(record.get("lap_number"))
        start = parse_time(record.get("date_start"))
        if driver is not None and number is not None and start is not None:
            by_driver[driver].append((start, number, record.get("lap_duration")))
    if not by_driver:
        return None
    windows = {driver: _windows(laps) for driver, laps in by_driver.items()}
    every = [w for laps in windows.values() for w in laps]
    firsts = [w.start for w in every if w.number == 1] or [w.start for w in every]
    return LapTimes(min(firsts), max(w.end for w in every), windows)
