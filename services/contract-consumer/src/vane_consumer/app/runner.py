"""The run loop around the ingest service."""

import logging
from collections.abc import Callable

from vane_consumer.app.ingest import IngestService
from vane_consumer.domain.errors import IngestAbortedError

logger = logging.getLogger(__name__)


def run(
    service: IngestService,
    should_stop: Callable[[], bool],
    beat: Callable[[], None] = lambda: None,
) -> int:
    """Run the service until asked to stop, then flush, commit and close.

    The final flush and close happen however the loop ends, including an
    unexpected error, so everything durable is committed and the connection
    is released. Messages that could not be delivered are never committed.

    Args:
        service: The ingest service to drive.
        should_stop: Polled between iterations; true requests a clean stop.
        beat: Called at the start of every iteration to signal liveness.

    Returns:
        0 after a clean stop; 1 when delivery failed for good or the final
        flush could not deliver everything.

    """
    aborted = False
    try:
        while not should_stop():
            beat()
            service.run_once()
    except IngestAbortedError:
        logger.error("stopping: delivery keeps failing")
        aborted = True
    finally:
        flushed = service.shutdown()
    return 0 if flushed and not aborted else 1
