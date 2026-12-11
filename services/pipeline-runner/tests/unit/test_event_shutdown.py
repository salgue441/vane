import time

from vane_runner.adapters.event_shutdown import EventShutdown


def test_a_new_shutdown_has_not_been_requested() -> None:
    assert EventShutdown().requested is False


def test_waiting_times_out_when_nothing_is_requested() -> None:
    started = time.monotonic()

    assert EventShutdown().wait(0.05) is False
    assert time.monotonic() - started >= 0.04


def test_a_request_is_visible_and_ends_the_wait_at_once() -> None:
    shutdown = EventShutdown()
    shutdown.request()
    started = time.monotonic()

    assert shutdown.requested is True
    assert shutdown.wait(5) is True
    assert time.monotonic() - started < 1
