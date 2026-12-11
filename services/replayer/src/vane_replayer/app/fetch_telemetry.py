"""Download what OpenF1 recorded about some races of a season.

Each race is matched to an OpenF1 session and downloaded into the cache piece
by piece. A piece already there is not asked for again, so an interrupted run
continues where it stopped, and a race is only used once all of it is there.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import count, takewhile

from vane_replayer.app.catalog import Catalog
from vane_replayer.domain.openf1 import (
    ApiSession,
    LapTimes,
    entries_by_number,
    lap_times,
    match_session,
    parse_sessions,
    whole_number,
)
from vane_replayer.domain.recording import RecordingMeta, chunk_name
from vane_replayer.domain.rows import SessionRow, SessionType
from vane_replayer.ports.openf1 import OpenF1Api, Window
from vane_replayer.ports.recordings import RecordingCache

logger = logging.getLogger(__name__)

CHUNK = timedelta(minutes=5)
"""Telemetry is asked for in windows this long: about 23 000 records each."""
_RECORDS = ("drivers", "stints", "race_control", "weather")
_TELEMETRY = ("car_data", "location")


@dataclass(frozen=True, slots=True)
class FetchReport:
    """What a download did, by round number.

    Attributes:
        fetched: Rounds downloaded by this run.
        already: Rounds that were complete before.
        skipped: Rounds that could not be downloaded, each with the reason.

    """

    fetched: tuple[int, ...] = ()
    already: tuple[int, ...] = ()
    skipped: tuple[tuple[int, str], ...] = ()

    def lines(self) -> list[str]:
        """Return the report as printable lines."""
        return [
            f"fetched rounds: {', '.join(map(str, self.fetched)) or 'none'}",
            f"already cached: {', '.join(map(str, self.already)) or 'none'}",
            *(f"skipped round {number}: {why}" for number, why in self.skipped),
        ]


class _Download:
    """One run: the collaborators and the season's session listing, asked for once."""

    def __init__(self, api: OpenF1Api, cache: RecordingCache, season: int) -> None:
        self._api = api
        self._cache = cache
        self._season = season
        self._listing: list[ApiSession] | None = None

    def sessions(self) -> list[ApiSession]:
        if self._listing is None:
            self._listing = parse_sessions(self._api.get("sessions", {"year": self._season}))
        return self._listing

    def session(self, session_key: int, ref: str) -> LapTimes | None:
        """Download a session; return its lap times, or None without any."""
        self._fetch(session_key, "laps", "laps", keep_empty=False)
        times = lap_times(
            self._cache.read(session_key, "laps") if self._cache.has(session_key, "laps") else []
        )
        if times is None:
            return None
        for name in _RECORDS:
            self._fetch(session_key, name, name)
        windows = _windows(times)
        for index, window in enumerate(windows):
            for endpoint in _TELEMETRY:
                self._fetch(session_key, endpoint, chunk_name(endpoint, index), window=window)
            logger.info("session %s: telemetry window %s/%s", session_key, index + 1, len(windows))
        self._cache.finish(RecordingMeta(ref, session_key, len(windows)))
        return times

    def _fetch(
        self,
        session_key: int,
        endpoint: str,
        name: str,
        *,
        window: Window | None = None,
        keep_empty: bool = True,
    ) -> None:
        if self._cache.has(session_key, name):
            return
        records = self._api.get(endpoint, {"session_key": session_key}, window)
        if records or keep_empty:
            self._cache.write(session_key, name, records)

    def unmatched_drivers(self, session_key: int, numbers: set[int]) -> list[int]:
        drivers = self._cache.read(session_key, "drivers")
        found = {n for d in drivers if (n := whole_number(d.get("driver_number"))) is not None}
        return sorted(found - numbers)


def _windows(times: LapTimes) -> list[Window]:
    """Cut the race into consecutive windows, the last reaching just past its end."""
    end = times.race_end + timedelta(seconds=1)
    starts = takewhile(lambda start: start < end, (times.race_start + CHUNK * i for i in count()))
    return [(start, min(start + CHUNK, end)) for start in starts]


def _races(catalog: Catalog, season: int) -> dict[int, SessionRow]:
    scope = catalog.scope(lambda year: year == season)
    numbers = {r.id: r.number for r in catalog.round_rows(scope)}
    return {
        numbers[s.round_id]: s
        for s in catalog.session_rows(scope, finished=True)
        if s.type is SessionType.R
    }


def fetch_telemetry(
    api: OpenF1Api,
    cache: RecordingCache,
    catalog: Catalog,
    *,
    season: int,
    rounds: Sequence[int],
) -> FetchReport:
    """Download the races of ``rounds`` in ``season`` that are not cached yet.

    Args:
        api: OpenF1.
        cache: Where recordings are kept.
        catalog: The dump, which says when each race was and who drove which car.
        season: The season's year.
        rounds: Round numbers to download.

    Returns:
        What happened to each round.

    """
    download = _Download(api, cache, season)
    races = _races(catalog, season)
    cached = {meta.session_ref for meta in cache.finished()}
    fetched: list[int] = []
    already: list[int] = []
    skipped: list[tuple[int, str]] = []
    for number in rounds:
        race = races.get(number)
        if race is None:
            skipped.append((number, f"no race in the dump for round {number} of {season}"))
        elif race.source_ref in cached:
            already.append(number)
        elif (match := match_session(race, download.sessions())) is None:
            skipped.append((number, "OpenF1 has no matching session"))
        elif download.session(match.session_key, race.source_ref) is None:
            skipped.append((number, "OpenF1 has no lap times for the session"))
        else:
            fetched.append(number)
            _report_unmatched(download, catalog, race, match.session_key, season)
    return FetchReport(tuple(fetched), tuple(already), tuple(skipped))


def _report_unmatched(
    download: _Download, catalog: Catalog, race: SessionRow, session_key: int, season: int
) -> None:
    scope = catalog.scope(lambda year: year == season)
    entries = [e for e in catalog.entry_rows(scope, is_final=True) if e.session_id == race.id]
    if missing := download.unmatched_drivers(session_key, set(entries_by_number(entries))):
        logger.warning("no entry for car numbers %s; their data is left out", missing)
