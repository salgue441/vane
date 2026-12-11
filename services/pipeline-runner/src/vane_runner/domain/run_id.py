"""Run identifiers: a UTC timestamp that sorts chronologically, plus a random token."""

import re
from datetime import UTC, datetime

RUN_ID_PATTERN = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{6}")
_TIME_FORMAT = "%Y%m%dT%H%M%S%fZ"


def format_run_id(moment: datetime, token: str) -> str:
    """Build a run id from a time and a six-character lowercase hex token.

    Args:
        moment: A timezone-aware time; it is converted to UTC and kept to
            the microsecond, so ids made by separate processes sort in the
            order they were made.
        token: Six lowercase hex digits that tell apart ids from one instant.

    Returns:
        An id such as ``20261210T231501042137Z-a1b2c3``. Ids sort
        chronologically as plain strings.

    Raises:
        ValueError: ``moment`` has no timezone.

    """
    if moment.tzinfo is None:
        raise ValueError("run id time needs a timezone")
    return f"{moment.astimezone(UTC).strftime(_TIME_FORMAT)}-{token}"


def run_id_time(run_id: str) -> datetime:
    """Return the UTC time encoded in ``run_id``."""
    stamp = run_id.partition("-")[0]
    return datetime.strptime(stamp, _TIME_FORMAT).replace(tzinfo=UTC)
