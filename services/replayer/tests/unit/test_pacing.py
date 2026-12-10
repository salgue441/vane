import pytest

from vane_replayer.domain.pacing import wait_seconds


@pytest.mark.parametrize(
    ("gap_ms", "speed", "max_idle", "expected"),
    [
        (600_000, 600.0, 5.0, 1.0),
        (6_000, 600.0, 5.0, 0.01),
        (86_400_000, 600.0, 5.0, 5.0),
        (0, 600.0, 5.0, 0.0),
        (-5_000, 600.0, 5.0, 0.0),
        (10_000, 1.0, 5.0, 5.0),
        (10_000, 1.0, 0.0, 0.0),
    ],
)
def test_wait_is_the_scaled_gap_capped_at_the_idle_limit(
    gap_ms: int, speed: float, max_idle: float, expected: float
) -> None:
    assert wait_seconds(gap_ms, speed=speed, max_idle_seconds=max_idle) == pytest.approx(expected)
