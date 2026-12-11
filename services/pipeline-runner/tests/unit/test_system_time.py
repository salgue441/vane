import re
from datetime import UTC, timedelta

from vane_runner.adapters.system_time import SystemClock, TimestampRunIds
from vane_runner.domain.run_id import run_id_time
from vane_runner.testing import FakeClock
from vane_snapshots import RUN_ID_PATTERN


def test_the_system_clock_reports_aware_utc_time() -> None:
    now = SystemClock().now()

    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_the_monotonic_clock_never_goes_back() -> None:
    clock = SystemClock()

    first = clock.monotonic()

    assert clock.monotonic() >= first


def test_ids_encode_the_clock_time_and_a_token() -> None:
    clock = FakeClock()
    ids = TimestampRunIds(clock, token=lambda: "abc123")

    run_id = ids.next_id()

    assert run_id == "20261210T100000000000Z-abc123"
    assert run_id_time(run_id) == clock.now().astimezone(UTC)


def test_the_default_token_is_six_lowercase_hex_digits() -> None:
    run_id = TimestampRunIds(FakeClock()).next_id()

    assert RUN_ID_PATTERN.fullmatch(run_id)
    assert re.fullmatch(r"[0-9a-f]{6}", run_id[-6:])


def test_ids_from_the_same_instant_still_increase() -> None:
    clock = FakeClock()
    ids = TimestampRunIds(clock, token=lambda: "000000")

    issued = [ids.next_id() for _ in range(3)]

    assert issued == sorted(issued)
    assert len(set(issued)) == 3


def test_ids_from_separate_processes_in_one_second_sort_in_creation_order() -> None:
    clock = FakeClock()
    first = TimestampRunIds(clock, token=lambda: "ffffff").next_id()
    clock.advance(0.001)

    second = TimestampRunIds(clock, token=lambda: "000000").next_id()

    assert second > first


def test_ids_follow_the_clock_when_it_moves_on() -> None:
    clock = FakeClock()
    ids = TimestampRunIds(clock, token=lambda: "000000")
    ids.next_id()
    clock.advance(60)

    assert ids.next_id() == "20261210T100100000000Z-000000"


def test_a_clock_that_steps_back_does_not_repeat_or_reorder_ids() -> None:
    clock = FakeClock()
    ids = TimestampRunIds(clock, token=lambda: "000000")
    clock.advance(10)
    first = ids.next_id()
    clock.advance(-10)

    assert ids.next_id() > first
