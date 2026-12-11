import json
from datetime import UTC, datetime
from typing import Any

import pytest

from vane_consumer.app.dlq_replay import DlqReplay, ReplayReport
from vane_consumer.domain.dlq import DlqRecord
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.replay import DroppedColumns, Revalidator
from vane_consumer.testing import (
    FakeDlqArchive,
    FakeLapHistory,
    FakeReplayLanding,
    car_sample,
    circuit_row,
    envelope,
)
from vane_contracts.catalog import default_registry

AT = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
OBJECT = "dlq/dt=2026-12-10/vane.f1.circuits-p0-0-9.parquet"


def letter(
    offset: int,
    payload: bytes,
    reason: str = "unknown_field",
    stream: str = "circuits",
) -> DlqRecord:
    return DlqRecord(stream, 1, reason, "", payload.decode(), f"vane.f1.{stream}", 0, offset, AT)


def drifted(offset: int) -> DlqRecord:
    return letter(offset, envelope("c", {**circuit_row(offset), "chaos_drift": None}, lsn=offset))


def lap(lap_id: int, number: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": f"00000000-0000-0000-0000-{lap_id:012d}",
        "source_ref": f"lap-{lap_id}",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "session_entry_id": "00000000-0000-0000-0000-00000000000e",
        "lap_number": number,
        "position": None,
        "lap_time_ms": 90_000,
        "is_deleted": False,
        **extra,
    }


def replay(
    archive: FakeDlqArchive,
    landing: FakeReplayLanding,
    *drop: str,
    history: FakeLapHistory | None = None,
) -> ReplayReport:
    registry = default_registry()
    revalidator = Revalidator(
        registry, Normaliser.from_registry(registry), DroppedColumns.parse(drop, registry)
    )
    return DlqReplay(archive, landing, history or FakeLapHistory(), revalidator).run()


def test_events_that_now_pass_are_landed_with_their_original_metadata() -> None:
    archive = FakeDlqArchive({OBJECT: [drifted(3), drifted(4)]})
    landing = FakeReplayLanding()

    report = replay(archive, landing, "circuits.chaos_drift")

    assert report.scanned == 2
    assert report.landed == {"circuits": 2}
    [(key, batch)] = landing.objects.items()
    assert key.startswith("circuits/dt=2026-12-10/replay-vane.f1.circuits-p0-0-9-")
    assert [(row.offset, row.lsn, row.ingested_at) for row in batch.rows] == [
        (3, 3, AT),
        (4, 4, AT),
    ]
    assert "chaos_drift" not in batch.rows[0].values


def test_replaying_twice_changes_nothing() -> None:
    archive = FakeDlqArchive({OBJECT: [drifted(3), drifted(4)]})
    landing = FakeReplayLanding()
    replay(archive, landing, "circuits.chaos_drift")
    landed = dict(landing.objects)

    report = replay(archive, landing, "circuits.chaos_drift")

    assert landing.objects == landed
    assert landing.writes == 1
    assert report.landed == {}
    assert report.already_landed == {"circuits": 2}


def test_without_dropping_the_column_drifted_events_stay_rejected() -> None:
    landing = FakeReplayLanding()

    report = replay(FakeDlqArchive({OBJECT: [drifted(3)]}), landing)

    assert landing.objects == {}
    assert report.rejected == {"unknown_field": 1}


def test_events_that_still_break_a_contract_are_counted_by_their_current_reason() -> None:
    bad = {**lap(1, 1, lap_time_ms=0), "chaos_drift": None}
    letters = [
        letter(1, envelope("c", bad), stream="laps"),
        letter(2, b"not json", reason="not_json"),
    ]
    archive = FakeDlqArchive({OBJECT: letters})

    report = replay(archive, FakeReplayLanding(), "laps.chaos_drift")

    assert report.rejected == {"non_positive_duration": 1, "not_json": 1}


def test_a_domain_rule_rejection_is_never_replayed() -> None:
    duplicate = letter(1, envelope("c", lap(2, 1)), reason="duplicate_lap_number", stream="laps")

    report = replay(FakeDlqArchive({OBJECT: [duplicate]}), FakeReplayLanding())

    assert report.rejected == {"duplicate_lap_number": 1}


def test_a_recovered_lap_cannot_take_a_number_bronze_already_has() -> None:
    drift_lap = {**lap(2, 1), "chaos_drift": None}
    archive = FakeDlqArchive({OBJECT: [letter(1, envelope("c", drift_lap), stream="laps")]})
    history = FakeLapHistory([("c", lap(1, 1))])

    report = replay(archive, FakeReplayLanding(), "laps.chaos_drift", history=history)

    assert report.rejected == {"duplicate_lap_number": 1}


def test_a_message_delivered_to_the_queue_twice_is_replayed_once() -> None:
    other = "dlq/dt=2026-12-11/vane.f1.circuits-p0-3-3.parquet"
    archive = FakeDlqArchive({OBJECT: [drifted(3)], other: [drifted(3)]})

    report = replay(archive, FakeReplayLanding(), "circuits.chaos_drift")

    assert (report.scanned, report.landed) == (1, {"circuits": 1})


def test_the_queue_itself_is_left_untouched() -> None:
    contents = {OBJECT: [drifted(3), letter(4, b"{}", reason="missing_op")]}
    archive = FakeDlqArchive(contents)

    replay(archive, FakeReplayLanding(), "circuits.chaos_drift")

    assert archive.contents == contents


def test_a_payload_without_a_row_image_is_rejected_not_fatal() -> None:
    letters = [letter(1, json.dumps({"op": "c"}).encode(), reason="malformed_envelope")]

    report = replay(FakeDlqArchive({OBJECT: letters}), FakeReplayLanding())

    assert report.rejected == {"malformed_envelope": 1}


@pytest.mark.parametrize(
    ("argument", "message"),
    [
        ("nodot", "STREAM.COLUMN"),
        ("nowhere.column", "unknown stream"),
        ("laps.lap_time_ms", "part of the contract"),
    ],
)
def test_only_columns_outside_the_contract_can_be_dropped(argument: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        DroppedColumns.parse([argument], default_registry())


def test_the_report_reads_as_a_summary() -> None:
    report = ReplayReport(7, {"pit_stops": 4}, {}, {"unknown_value": 2, "null_reference": 1})

    assert report.lines() == [
        "dead letters scanned: 7",
        "landed: pit_stops=4",
        "already landed: none",
        "still rejected: null_reference=1 unknown_value=2",
    ]


def test_a_quarantined_telemetry_sample_is_replayed_through_its_own_decoder() -> None:
    payload = json.dumps({**car_sample(), "chaos_drift": None})
    drift = DlqRecord(
        "telemetry_car", 1, "unknown_field", "", payload, "vane.telemetry.car", 0, 17, AT
    )
    landing = FakeReplayLanding()

    report = replay(
        FakeDlqArchive({"dlq/dt=2026-12-10/t.parquet": [drift]}),
        landing,
        "telemetry_car.chaos_drift",
    )

    assert report.landed == {"telemetry_car": 1}
    [batch] = landing.objects.values()
    assert (batch.rows[0].lsn, batch.rows[0].values["speed_kph"]) == (17, 287)
