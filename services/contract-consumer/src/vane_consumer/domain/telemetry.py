"""Decoding of plain telemetry messages.

A telemetry message is the record itself: there is no envelope, no operation
and no log position. Every sample is an insert, ordered by its broker offset
and dated by the time the reading was taken.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from vane_consumer.domain.envelope import (
    CdcEvent,
    Op,
    Tombstone,
    Undecodable,
    parse_object,
)

DEFAULT_TELEMETRY_PREFIX = "vane.telemetry."
_STREAM_PREFIX = "telemetry_"


def decode_telemetry(
    topic: str,
    value: bytes | None,
    offset: int,
    *,
    topic_prefix: str = DEFAULT_TELEMETRY_PREFIX,
) -> CdcEvent | Tombstone | Undecodable:
    """Decode a telemetry message without ever raising.

    Args:
        topic: Topic the record came from; ``<prefix>car`` carries the stream
            ``telemetry_car``.
        value: Raw record value, or None for a tombstone.
        offset: Broker offset, which stands in for the log position.
        topic_prefix: Prefix of the telemetry topics.

    Returns:
        The sample as an insert event, a Tombstone for a null value, or
        Undecodable with a reason.

    """
    if value is None:
        return Tombstone()
    stream = _STREAM_PREFIX + topic.removeprefix(topic_prefix)
    parsed = parse_object(stream, value)
    if isinstance(parsed, Undecodable):
        return parsed
    return CdcEvent(stream, Op.CREATE, offset, _epoch_ms(parsed), parsed, {})


def _epoch_ms(record: Mapping[str, Any]) -> int:
    """Return when the sample was taken, or zero for the contract to judge."""
    try:
        moment = datetime.fromisoformat(record["recorded_at"])
    except (KeyError, TypeError, ValueError):
        return 0
    return round(moment.timestamp() * 1000) if moment.tzinfo else 0
