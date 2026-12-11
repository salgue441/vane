import json
from typing import Any

import pytest

from vane_consumer.domain.envelope import (
    CdcEvent,
    DecodeReason,
    Op,
    Tombstone,
    Undecodable,
    decode_debezium,
)
from vane_contracts.domain.result import ViolationReason

TOPIC = "vane.f1.circuits"


def envelope(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "before": None,
        "after": {"id": "a", "name": "Ring"},
        "op": "c",
        "source": {"lsn": 101, "ts_ms": 1700},
        "ts_ms": 1800,
    }
    base.update(overrides)
    return base


def encode(value: object) -> bytes:
    return json.dumps(value).encode()


def test_a_create_event_carries_the_after_image() -> None:
    event = decode_debezium(TOPIC, encode(envelope()))
    assert event == CdcEvent(
        stream="circuits",
        op=Op.CREATE,
        lsn=101,
        source_ts_ms=1700,
        record={"id": "a", "name": "Ring"},
        key={},
    )


def test_an_update_event_carries_the_after_image() -> None:
    value = envelope(op="u", before={"id": "a", "name": "Old"})
    event = decode_debezium(TOPIC, encode(value))
    assert isinstance(event, CdcEvent)
    assert event.op is Op.UPDATE
    assert event.record["name"] == "Ring"


def test_a_delete_event_carries_the_before_image() -> None:
    value = envelope(op="d", before={"id": "a", "name": "Gone"}, after=None)
    event = decode_debezium(TOPIC, encode(value))
    assert isinstance(event, CdcEvent)
    assert event.op is Op.DELETE
    assert event.record == {"id": "a", "name": "Gone"}


def test_a_snapshot_read_is_treated_like_a_create() -> None:
    event = decode_debezium(TOPIC, encode(envelope(op="r")))
    assert isinstance(event, CdcEvent)
    assert event.op is Op.READ


def test_the_key_is_parsed_when_present() -> None:
    event = decode_debezium(TOPIC, encode(envelope()), key=b'{"id": "a"}')
    assert isinstance(event, CdcEvent)
    assert event.key == {"id": "a"}


@pytest.mark.parametrize("key", [b"not json", b"[1]", b"\xff"])
def test_an_unusable_key_is_tolerated(key: bytes) -> None:
    event = decode_debezium(TOPIC, encode(envelope()), key=key)
    assert isinstance(event, CdcEvent)
    assert event.key == {}


def test_the_stream_is_the_topic_without_the_prefix() -> None:
    event = decode_debezium("vane.f1.session_entries", encode(envelope()))
    assert isinstance(event, CdcEvent)
    assert event.stream == "session_entries"


def test_a_topic_outside_the_prefix_keeps_its_full_name_as_stream() -> None:
    event = decode_debezium("other.topic", encode(envelope()))
    assert isinstance(event, CdcEvent)
    assert event.stream == "other.topic"


def test_the_prefix_is_configurable() -> None:
    event = decode_debezium("x.y.drivers", encode(envelope()), topic_prefix="x.y.")
    assert isinstance(event, CdcEvent)
    assert event.stream == "drivers"


def test_a_null_value_is_a_tombstone() -> None:
    assert decode_debezium(TOPIC, None) == Tombstone()


def test_an_empty_value_is_not_json() -> None:
    result = decode_debezium(TOPIC, b"")
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.NOT_JSON


@pytest.mark.parametrize("value", [b"garbage", b"{", b"\xff\xfe", b"NaN"])
def test_bytes_that_are_not_json_are_undecodable(value: bytes) -> None:
    result = decode_debezium(TOPIC, value)
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.NOT_JSON
    assert result.stream == "circuits"


@pytest.mark.parametrize("value", [b"[1, 2]", b'"text"', b"42", b"null", b"true"])
def test_json_that_is_not_an_object_is_undecodable(value: bytes) -> None:
    result = decode_debezium(TOPIC, value)
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.NOT_OBJECT


def test_an_envelope_without_op_is_undecodable() -> None:
    value = envelope()
    del value["op"]
    result = decode_debezium(TOPIC, encode(value))
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.MISSING_OP


@pytest.mark.parametrize("op", ["x", "", 7, None, "C"])
def test_an_unknown_op_is_undecodable(op: object) -> None:
    result = decode_debezium(TOPIC, encode(envelope(op=op)))
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.UNKNOWN_OP


def test_a_truncate_op_is_unknown() -> None:
    result = decode_debezium(TOPIC, encode(envelope(op="t")))
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.UNKNOWN_OP


@pytest.mark.parametrize(
    ("op", "before", "after"),
    [("c", None, None), ("u", None, [1]), ("r", None, "x"), ("d", None, None), ("d", 3, None)],
)
def test_a_missing_or_malformed_image_is_undecodable(
    op: str, before: object, after: object
) -> None:
    result = decode_debezium(TOPIC, encode(envelope(op=op, before=before, after=after)))
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.MALFORMED_ENVELOPE


@pytest.mark.parametrize(
    "source",
    [None, "x", {}, {"lsn": 1}, {"ts_ms": 1}, {"lsn": "1", "ts_ms": 1}, {"lsn": True, "ts_ms": 1}],
)
def test_a_missing_or_malformed_source_is_undecodable(source: object) -> None:
    result = decode_debezium(TOPIC, encode(envelope(source=source)))
    assert isinstance(result, Undecodable)
    assert result.reason is DecodeReason.MALFORMED_ENVELOPE


def test_the_detail_never_contains_the_payload() -> None:
    result = decode_debezium(TOPIC, encode(envelope(op="x", after={"secret": "hunter2"})))
    assert isinstance(result, Undecodable)
    assert "hunter2" not in result.detail


def test_decode_reasons_do_not_overlap_violation_reasons() -> None:
    assert {r.value for r in DecodeReason}.isdisjoint({r.value for r in ViolationReason})
