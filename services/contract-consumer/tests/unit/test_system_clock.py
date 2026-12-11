from datetime import UTC, datetime, timedelta

from vane_consumer.adapters.clock import SystemClock


def test_now_is_timezone_aware_utc_and_current() -> None:
    now = SystemClock().now()
    assert now.tzinfo is UTC
    assert abs(datetime.now(UTC) - now) < timedelta(seconds=5)


def test_sleep_waits_roughly_the_requested_time() -> None:
    clock = SystemClock()
    before = clock.now()
    clock.sleep(0.05)
    assert clock.now() - before >= timedelta(milliseconds=45)
