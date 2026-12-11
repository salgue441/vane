import json
from pathlib import Path
from typing import Any

import pytest

from vane_consumer.domain.envelope import CdcEvent, Op, decode_debezium
from vane_consumer.domain.normaliser import Normaliser
from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid

FIXTURES = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "cdc"
FILES = sorted(FIXTURES.glob("*.json"))


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())  # type: ignore[no-any-return]  # json.loads is Any


def test_every_stream_read_from_the_database_has_a_fixture() -> None:
    names = {path.name.split(".")[0] for path in FILES}
    streams = default_registry().streams()
    assert names == {stream for stream in streams if not stream.startswith("telemetry_")}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_a_captured_envelope_decodes_normalises_and_validates(path: Path) -> None:
    captured = load(path)
    registry = default_registry()
    event = decode_debezium(
        captured["topic"],
        json.dumps(captured["value"]).encode(),
        json.dumps(captured["key"]).encode(),
    )
    assert isinstance(event, CdcEvent)
    assert event.op is Op(path.stem.split(".")[1])
    assert event.key == captured["key"]
    result = registry.validate(
        event.stream, Normaliser.from_registry(registry).normalise(event.stream, event.record)
    )
    assert isinstance(result, Valid), result
