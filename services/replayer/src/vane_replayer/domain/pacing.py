"""Pacing of a replay against wall-clock time."""


def wait_seconds(gap_ms: int, *, speed: float, max_idle_seconds: float) -> float:
    """Return how long to wait before an event, in wall-clock seconds.

    The wait is the simulated gap divided by ``speed``, never more than
    ``max_idle_seconds`` and never negative.

    Args:
        gap_ms: Simulated milliseconds since the previous event.
        speed: Simulated seconds per wall-clock second.
        max_idle_seconds: Upper bound on the wait.

    """
    if gap_ms <= 0:
        return 0.0
    return min(gap_ms / 1000 / speed, max_idle_seconds)
