"""Telemetry records as the messages the replay publishes.

A message carries our session and driver ids, the source's time of the reading
and the values as the source gave them: judging them is the contracts' job.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from operator import attrgetter
from uuid import UUID

from vane_replayer.domain.openf1 import LapTimes, Record, parse_time, whole_number

CAR_TOPIC = "vane.telemetry.car"
POSITION_TOPIC = "vane.telemetry.position"

_CAR_FIELDS = {
    "speed_kph": "speed",
    "rpm": "rpm",
    "gear": "n_gear",
    "throttle_pct": "throttle",
    "brake_pct": "brake",
    "drs": "drs",
}


@dataclass(frozen=True, slots=True)
class Sample:
    """A message and when to publish it on the replay's clock."""

    at_ms: int
    topic: str
    key: str
    value: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class TelemetryContext:
    """What turns a session's records into messages.

    Attributes:
        session_id: Our id of the session.
        drivers: Our driver ids by car number.
        times: The session's laps on the source's clock.
        origin_ms: When the replayed session starts.

    """

    session_id: UUID
    drivers: Mapping[int, UUID]
    times: LapTimes
    origin_ms: int


def samples(
    car: Iterable[Record], position: Iterable[Record], context: TelemetryContext
) -> list[Sample]:
    """Turn car and position records into messages, in time order.

    Records of cars without an entry, or without a time, are dropped. A car
    message also says which lap the driver was on.
    """
    found = [s for record in car if (s := _sample(CAR_TOPIC, record, context))]
    found += [s for record in position if (s := _sample(POSITION_TOPIC, record, context))]
    return sorted(found, key=attrgetter("at_ms"))


def _sample(topic: str, record: Record, context: TelemetryContext) -> Sample | None:
    number = whole_number(record.get("driver_number"))
    moment = parse_time(record.get("date"))
    if number is None or number not in context.drivers or moment is None:
        return None
    driver = context.drivers[number]
    value: dict[str, object] = {
        "session_id": str(context.session_id),
        "driver_id": str(driver),
        "recorded_at": record["date"],
    }
    if topic == CAR_TOPIC:
        value["lap_number"] = context.times.lap_at(number, moment)
        value |= {name: record.get(source) for name, source in _CAR_FIELDS.items()}
    else:
        value |= {axis: record.get(axis) for axis in ("x", "y", "z")}
    at_ms = context.origin_ms + context.times.offset_ms(moment)
    return Sample(at_ms, topic, f"{context.session_id}:{driver}", value)
