"""Plain telemetry messages share validation and landing with CDC events."""

import json
from typing import Any

import pytest

from vane_consumer.domain.decoding import TopicDecoder
from vane_consumer.domain.envelope import CdcEvent, DecodeReason, Op, Tombstone, Undecodable
from vane_consumer.domain.messages import RawMessage
from vane_consumer.testing import car_sample, circuit_row, envelope

CAR = "vane.telemetry.car"
DECODER = TopicDecoder("vane.f1.", "vane.telemetry.")


def raw(topic: str, value: object, offset: int = 41) -> RawMessage:
    payload = value if value is None or isinstance(value, bytes) else json.dumps(value).encode()
    return RawMessage(topic, 0, offset, None, payload)


@pytest.mark.parametrize(
    ("topic", "stream"),
    [(CAR, "telemetry_car"), ("vane.telemetry.position", "telemetry_position")],
)
def test_the_stream_comes_from_the_telemetry_topic(topic: str, stream: str) -> None:
    event = DECODER.decode(raw(topic, car_sample()))

    assert isinstance(event, CdcEvent)
    assert event.stream == stream


def test_a_sample_is_an_insert_ordered_by_its_offset_and_dated_by_its_reading() -> None:
    event = DECODER.decode(raw(CAR, car_sample(recorded_at="2024-03-09T17:00:00.250000+00:00")))

    assert isinstance(event, CdcEvent)
    assert (event.op, event.lsn) == (Op.CREATE, 41)
    assert event.source_ts_ms == 1_710_003_600_250
    assert event.record == car_sample(recorded_at="2024-03-09T17:00:00.250000+00:00")


@pytest.mark.parametrize("recorded_at", [None, 12, "yesterday", "2024-03-09T17:00:00"])
def test_an_unusable_time_is_left_for_the_contract_to_reject(recorded_at: Any) -> None:
    event = DECODER.decode(raw(CAR, car_sample(recorded_at=recorded_at)))

    assert isinstance(event, CdcEvent)
    assert event.source_ts_ms == 0


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (b"{", DecodeReason.NOT_JSON),
        (b"[1]", DecodeReason.NOT_OBJECT),
        (b'{"x": NaN}', DecodeReason.NOT_JSON),
    ],
)
def test_bytes_that_are_not_an_object_are_undecodable(value: bytes, reason: DecodeReason) -> None:
    result = DECODER.decode(raw(CAR, value))

    assert isinstance(result, Undecodable)
    assert (result.stream, result.reason) == ("telemetry_car", reason)


def test_a_null_value_is_a_tombstone() -> None:
    assert isinstance(DECODER.decode(raw(CAR, None)), Tombstone)


def test_other_topics_are_decoded_as_change_events() -> None:
    event = DECODER.decode(raw("vane.f1.circuits", envelope("u", circuit_row(1), lsn=9)))

    assert isinstance(event, CdcEvent)
    assert (event.stream, event.op, event.lsn) == ("circuits", Op.UPDATE, 9)
