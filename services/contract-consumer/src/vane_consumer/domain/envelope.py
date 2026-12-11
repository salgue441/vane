"""Decoding of Debezium change events from raw broker bytes.

Only the shape of the envelope is handled here. Converting the values inside
a row to the forms the contracts accept is the normaliser's job.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

DEFAULT_TOPIC_PREFIX = "vane.f1."


class Op(StrEnum):
    """Debezium operation codes this consumer lands."""

    CREATE = "c"
    UPDATE = "u"
    DELETE = "d"
    READ = "r"


class DecodeReason(StrEnum):
    """Why raw bytes could not be turned into a change event."""

    NOT_JSON = "not_json"
    NOT_OBJECT = "not_an_object"
    MISSING_OP = "missing_op"
    UNKNOWN_OP = "unknown_op"
    MALFORMED_ENVELOPE = "malformed_envelope"


@dataclass(frozen=True, slots=True)
class CdcEvent:
    """One decoded row change.

    Attributes:
        stream: Stream the event belongs to, derived from the topic.
        op: Kind of change.
        lsn: Postgres log sequence number of the change.
        source_ts_ms: Commit time at the source, in epoch milliseconds.
        record: The row image: ``after``, or ``before`` for a delete.
        key: The parsed message key, empty when absent or unusable.

    """

    stream: str
    op: Op
    lsn: int
    source_ts_ms: int
    record: Mapping[str, Any]
    key: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Tombstone:
    """A record with a null value; there is nothing to land."""


@dataclass(frozen=True, slots=True)
class Undecodable:
    """Bytes that are not a usable Debezium envelope.

    Attributes:
        stream: Stream derived from the topic, for routing the quarantine.
        reason: Why decoding failed.
        detail: Human-readable explanation that never repeats payload values.

    """

    stream: str
    reason: DecodeReason
    detail: str


def stream_of(topic: str, topic_prefix: str = DEFAULT_TOPIC_PREFIX) -> str:
    """Return the stream a topic carries, or the topic itself outside the prefix."""
    return topic.removeprefix(topic_prefix)


def decode_debezium(
    topic: str,
    value: bytes | None,
    key: bytes | None = None,
    *,
    topic_prefix: str = DEFAULT_TOPIC_PREFIX,
) -> CdcEvent | Tombstone | Undecodable:
    """Decode a Debezium envelope without ever raising.

    Args:
        topic: Topic the record came from.
        value: Raw record value, or None for a tombstone.
        key: Raw record key; an unusable key is ignored.
        topic_prefix: Prefix removed from the topic to obtain the stream.

    Returns:
        A CdcEvent, a Tombstone for a null value, or Undecodable with a reason.

    """
    if value is None:
        return Tombstone()
    stream = stream_of(topic, topic_prefix)
    parsed = parse_object(stream, value)
    if isinstance(parsed, Undecodable):
        return parsed
    return _to_event(stream, parsed, _parse_key(key))


def parse_object(stream: str, value: bytes) -> dict[str, Any] | Undecodable:
    """Parse a message value that must be a JSON object, without ever raising."""
    parsed = _parse_object(value)
    if isinstance(parsed, DecodeReason):
        return Undecodable(stream, parsed, _DETAIL[parsed])
    return parsed


_DETAIL = {
    DecodeReason.NOT_JSON: "value is not valid JSON",
    DecodeReason.NOT_OBJECT: "value is JSON but not an object",
}


def _reject_constant(name: str) -> object:
    raise ValueError(name)


def _parse_object(value: bytes) -> dict[str, Any] | DecodeReason:
    try:
        parsed = json.loads(value, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return DecodeReason.NOT_JSON
    if not isinstance(parsed, dict):
        return DecodeReason.NOT_OBJECT
    return parsed


def _parse_key(key: bytes | None) -> Mapping[str, Any]:
    if key is None:
        return {}
    try:
        parsed = json.loads(key)
    except (ValueError, RecursionError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _to_event(
    stream: str, envelope: dict[str, Any], key: Mapping[str, Any]
) -> CdcEvent | Undecodable:
    if "op" not in envelope:
        return Undecodable(stream, DecodeReason.MISSING_OP, "envelope has no op")
    try:
        op = Op(envelope["op"])
    except ValueError:
        return Undecodable(stream, DecodeReason.UNKNOWN_OP, "envelope op is not supported")
    return _complete(stream, op, envelope, key)


def _complete(
    stream: str, op: Op, envelope: dict[str, Any], key: Mapping[str, Any]
) -> CdcEvent | Undecodable:
    image = envelope.get("before" if op is Op.DELETE else "after")
    if not isinstance(image, dict):
        name = "before" if op is Op.DELETE else "after"
        return Undecodable(stream, DecodeReason.MALFORMED_ENVELOPE, f"{name} image is missing")
    source = envelope.get("source")
    lsn, ts_ms = _source_fields(source)
    if lsn is None or ts_ms is None:
        return Undecodable(
            stream, DecodeReason.MALFORMED_ENVELOPE, "source lsn or ts_ms is missing"
        )
    return CdcEvent(stream, op, lsn, ts_ms, image, key)


def _source_fields(source: object) -> tuple[int | None, int | None]:
    if not isinstance(source, dict):
        return None, None
    return _as_int(source.get("lsn")), _as_int(source.get("ts_ms"))


def _as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
