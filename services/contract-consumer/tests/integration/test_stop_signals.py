import os
import signal
import threading

import pytest

from vane_consumer.adapters.shutdown import install_stop_handlers

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_a_termination_signal_sets_the_stop_event(sig: signal.Signals) -> None:
    stop = threading.Event()
    restore = install_stop_handlers(stop)
    try:
        os.kill(os.getpid(), sig)
        assert stop.wait(timeout=2)
    finally:
        restore()


def test_restoring_brings_back_the_previous_handlers() -> None:
    before = signal.getsignal(signal.SIGTERM)
    install_stop_handlers(threading.Event())()
    assert signal.getsignal(signal.SIGTERM) is before
