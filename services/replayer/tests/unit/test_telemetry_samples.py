"""Telemetry records as messages on the replay's clock."""

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Valid
from vane_replayer.domain.ids import derive_id
from vane_replayer.domain.openf1 import lap_times
from vane_replayer.domain.telemetry import CAR_TOPIC, POSITION_TOPIC, TelemetryContext, samples
from vane_replayer.testing import synthetic_records

ORIGIN = 5_000
SESSION = derive_id("session")
DRIVERS = {1: derive_id("one"), 4: derive_id("four")}


def context() -> TelemetryContext:
    times = lap_times(synthetic_records("laps"))
    assert times is not None
    return TelemetryContext(SESSION, DRIVERS, times, ORIGIN)


def all_samples() -> list[tuple[int, str, str, dict[str, object]]]:
    found = samples(synthetic_records("car_data"), synthetic_records("location"), context())
    return [(s.at_ms, s.topic, s.key, dict(s.value)) for s in found]


def test_samples_of_both_streams_come_out_in_time_order() -> None:
    found = all_samples()

    assert [at for at, *_ in found] == sorted(at for at, *_ in found)
    assert {topic for _, topic, *_ in found} == {CAR_TOPIC, POSITION_TOPIC}
    assert found[0][0] == ORIGIN + 10_000


def test_cars_nobody_drove_are_left_out() -> None:
    assert len(all_samples()) == 2 * 2 * 5 * 4


def test_a_car_sample_carries_our_ids_the_lap_and_the_source_time() -> None:
    _, _, key, value = next(s for s in all_samples() if s[1] == CAR_TOPIC)

    assert key == f"{SESSION}:{DRIVERS[1]}"
    assert value == {
        "session_id": str(SESSION),
        "driver_id": str(DRIVERS[1]),
        "recorded_at": "2024-04-21T07:03:10+00:00",
        "lap_number": 1,
        "speed_kph": 311,
        "rpm": 10000,
        "gear": 8,
        "throttle_pct": 100,
        "brake_pct": 0,
        "drs": 12,
    }


def test_every_message_satisfies_its_contract() -> None:
    registry = default_registry()
    streams = {CAR_TOPIC: "telemetry_car", POSITION_TOPIC: "telemetry_position"}

    for _, topic, _, value in all_samples():
        assert isinstance(registry.validate(streams[topic], value), Valid)


def test_a_bad_reading_is_passed_on_for_the_contract_to_judge() -> None:
    record = {"driver_number": 1, "date": "2024-04-21T07:03:10+00:00", "speed": 999}

    [sample] = samples([record], [], context())

    assert sample.value["speed_kph"] == 999
    assert sample.value["rpm"] is None


def test_a_record_without_a_time_is_dropped() -> None:
    assert samples([{"driver_number": 1, "date": None}], [], context()) == []
