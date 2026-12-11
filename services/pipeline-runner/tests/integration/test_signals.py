import os
import signal

import pytest

from vane_runner.adapters.event_shutdown import EventShutdown, install_stop_signals

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_stop_signals_request_a_shutdown_and_do_not_kill_the_process(signum: int) -> None:
    shutdown = EventShutdown()
    restore = install_stop_signals(shutdown)
    try:
        os.kill(os.getpid(), signum)

        assert shutdown.wait(5) is True
    finally:
        restore()


def test_restoring_puts_the_previous_handlers_back() -> None:
    before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))

    restore = install_stop_signals(EventShutdown())
    restore()

    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before
