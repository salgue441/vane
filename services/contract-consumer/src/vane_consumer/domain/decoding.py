"""Choosing the decoder of a message by the topic it came from.

The decoders hide the two envelopes the consumer reads, Debezium change events
and plain telemetry messages. Everything after them, contracts, rules and
landing, is shared.
"""

from dataclasses import dataclass
from typing import Protocol

from vane_consumer.domain.envelope import (
    DEFAULT_TOPIC_PREFIX,
    CdcEvent,
    Tombstone,
    Undecodable,
    decode_debezium,
)
from vane_consumer.domain.messages import RawMessage
from vane_consumer.domain.telemetry import DEFAULT_TELEMETRY_PREFIX, decode_telemetry

type Decoded = CdcEvent | Tombstone | Undecodable


class MessageDecoder(Protocol):
    """Turns a raw message into an event, without ever raising."""

    def decode(self, raw: RawMessage) -> Decoded:
        """Decode one message."""
        ...


@dataclass(frozen=True, slots=True)
class DebeziumDecoder:
    """Decodes the change events of the operational tables."""

    topic_prefix: str = DEFAULT_TOPIC_PREFIX

    def decode(self, raw: RawMessage) -> Decoded:
        """Decode a Debezium envelope."""
        return decode_debezium(raw.topic, raw.value, raw.key, topic_prefix=self.topic_prefix)


@dataclass(frozen=True, slots=True)
class TelemetryDecoder:
    """Decodes plain telemetry messages."""

    topic_prefix: str = DEFAULT_TELEMETRY_PREFIX

    def decode(self, raw: RawMessage) -> Decoded:
        """Decode a telemetry message."""
        return decode_telemetry(raw.topic, raw.value, raw.offset, topic_prefix=self.topic_prefix)


@dataclass(frozen=True, slots=True)
class TopicDecoder:
    """Sends telemetry topics to one decoder and everything else to the other."""

    cdc_prefix: str = DEFAULT_TOPIC_PREFIX
    telemetry_prefix: str = DEFAULT_TELEMETRY_PREFIX

    def decode(self, raw: RawMessage) -> Decoded:
        """Decode a message with the decoder of its topic."""
        decoder: MessageDecoder = DebeziumDecoder(self.cdc_prefix)
        if raw.topic.startswith(self.telemetry_prefix):
            decoder = TelemetryDecoder(self.telemetry_prefix)
        return decoder.decode(raw)
