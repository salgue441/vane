"""Stints, race control messages and weather as events of a replayed session.

A moment of the source's session is placed on the replay's clock by how long
after the start of the race it was. Anything from before the start arrives when
the session goes live.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import blake2b
from operator import attrgetter
from uuid import UUID

from vane_replayer.domain.events import Event, Update, Upsert
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.openf1 import LapTimes, Record, parse_time, whole_number
from vane_replayer.domain.rows import RaceControlRow, SessionEntryRow, StintRow, WeatherRow
from vane_replayer.domain.tables import Table

_HUNDREDTH = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class OpenF1Session:
    """What OpenF1 recorded about one session, with what places it among our rows.

    Attributes:
        session_key: OpenF1's key of the session.
        session_id: Our id of the session.
        entries: Our entries by car number.
        times: The session's laps on the source's clock.
        origin_ms: When the replayed session starts.
        stints: Stint records.
        race_control: Race control records.
        weather: Weather records.

    """

    session_key: int
    session_id: UUID
    entries: Mapping[int, SessionEntryRow]
    times: LapTimes
    origin_ms: int
    stints: Sequence[Record]
    race_control: Sequence[Record]
    weather: Sequence[Record]

    def at_ms(self, moment: datetime) -> int:
        """Place a moment of the source on the replay's clock."""
        return self.origin_ms + max(0, self.times.offset_ms(moment))


def recorded_events(session: OpenF1Session) -> list[Event]:
    """Return the session's OpenF1 events, in time order.

    A stint is inserted when its first lap starts, with no last lap, and gets
    it when that lap ends. Stints of cars without an entry are dropped, as are
    records without a time.
    """
    events = [*_stints(session), *_messages(session), *_weather(session)]
    return sorted(events, key=attrgetter("at_ms"))


def _stints(session: OpenF1Session) -> list[Event]:
    events: list[Event] = []
    seen: set[tuple[int, int]] = set()
    for record in session.stints:
        driver = whole_number(record.get("driver_number"))
        number = whole_number(record.get("stint_number"))
        first = whole_number(record.get("lap_start"))
        if driver is None or driver not in session.entries or number is None or first is None:
            continue
        if (driver, number) in seen:
            continue
        seen.add((driver, number))
        events.extend(_stint(session, record, driver, number, first))
    return events


def _stint(
    session: OpenF1Session, record: Record, driver: int, number: int, first: int
) -> list[Event]:
    ref = f"openf1:stint:{session.session_key}:{driver}:{number}"
    compound = record.get("compound")
    row = StintRow(
        id=derive_id(ref),
        source_ref=ref,
        session_entry_id=session.entries[driver].id,
        stint_number=number,
        compound=str(compound) if compound is not None else None,
        lap_start=first,
        lap_end=None,
        tyre_age_at_start=whole_number(record.get("tyre_age_at_start")),
    )
    opened = session.times.start_of(driver, first) or session.times.race_start
    events: list[Event] = [Upsert(session.at_ms(opened), row)]
    last = whole_number(record.get("lap_end"))
    if last is not None:
        closed = session.times.end_of(driver, last) or session.times.race_end
        events.append(Update(session.at_ms(closed), Table.STINTS, row.id, {"lap_end": last}))
    return events


def _text(value: object) -> str | None:
    return str(value) if value is not None else None


def _messages(session: OpenF1Session) -> list[Event]:
    rows: dict[str, Upsert] = {}
    for record in session.race_control:
        moment = parse_time(record.get("date"))
        if moment is None:
            continue
        message = _text(record.get("message")) or ""
        digest = blake2b(message.encode(), digest_size=6).hexdigest()
        ref = f"openf1:race_control:{session.session_key}:{record.get('date')}:{digest}"
        row = RaceControlRow(
            id=derive_id(ref),
            source_ref=ref,
            session_id=session.session_id,
            recorded_at=moment,
            category=_text(record.get("category")) or "",
            message=message,
            flag=_text(record.get("flag")),
            scope=_text(record.get("scope")),
            sector=whole_number(record.get("sector")),
            driver_number=whole_number(record.get("driver_number")),
            lap_number=whole_number(record.get("lap_number")),
        )
        rows[ref] = Upsert(session.at_ms(moment), row)
    return list(rows.values())


def _reading(value: object) -> Decimal | None:
    if not isinstance(value, int | float):
        return None
    return Decimal(str(value)).quantize(_HUNDREDTH)


def _weather(session: OpenF1Session) -> list[Event]:
    rows: dict[str, Upsert] = {}
    for record in session.weather:
        moment = parse_time(record.get("date"))
        if moment is None:
            continue
        ref = f"openf1:weather:{session.session_key}:{record.get('date')}"
        row = WeatherRow(
            id=derive_id(ref),
            source_ref=ref,
            session_id=session.session_id,
            recorded_at=moment,
            air_temperature_c=_reading(record.get("air_temperature")),
            track_temperature_c=_reading(record.get("track_temperature")),
            humidity_pct=_reading(record.get("humidity")),
            pressure_mbar=_reading(record.get("pressure")),
            rainfall=bool(record.get("rainfall")),
            wind_direction_deg=whole_number(record.get("wind_direction")),
            wind_speed_mps=_reading(record.get("wind_speed")),
        )
        rows[ref] = Upsert(session.at_ms(moment), row)
    return list(rows.values())
