"""Median/MAD based scoring of one column of numbers."""

import statistics
from collections.abc import Sequence

# Scales that make the median absolute deviation and the mean absolute deviation
# consistent with the standard deviation of a normal distribution.
MAD_SCALE = 0.6745
MEAN_AD_SCALE = 1.253314
UNBOUNDED_SCORE = 1e6


def robust_scores(column: Sequence[float]) -> list[float]:
    """Return the absolute robust z-score of each value in ``column``.

    Uses the median and the median absolute deviation (MAD). When the MAD is
    zero (more than half the values are equal) it falls back to the mean
    absolute deviation; when that is also zero every value equals the median,
    deviations score 0.0 and any other value would score ``UNBOUNDED_SCORE``.
    """
    median = statistics.median(column)
    deviations = [abs(x - median) for x in column]
    mad = statistics.median(deviations)
    if mad > 0.0:
        return [MAD_SCALE * d / mad for d in deviations]
    mean_ad = statistics.fmean(deviations)
    if mean_ad > 0.0:
        return [d / (MEAN_AD_SCALE * mean_ad) for d in deviations]
    return [0.0 if d == 0.0 else UNBOUNDED_SCORE for d in deviations]
