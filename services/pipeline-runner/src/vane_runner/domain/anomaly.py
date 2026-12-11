"""Scores of data quality: unusual dead-letter traffic and unusual laps.

Both keep the raw scores next to the verdicts, so a reader of the health record
can apply thresholds of its own.
"""

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from vane_models.domain.anomaly import AnomalyScore
from vane_runner.domain.settings import AnomalySettings

MIN_SESSION_LAPS = 20
"""Fewer laps than this say too little about what is normal in a session."""


class Detector(Protocol):
    """What scoring needs of an anomaly detector; ``vane_models`` detectors fit."""

    def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
        """Score each row; larger is more unusual."""
        ...


type DetectorFactory = Callable[[], Detector]


@dataclass(frozen=True, slots=True)
class DlqBucket:
    """Dead letters quarantined in one interval.

    Attributes:
        start: Beginning of the interval, UTC.
        count: Dead letters quarantined in it.
        zscore: Robust z-score of the count within the series.
        is_spike: Unusual, and above the typical count.

    """

    start: datetime
    count: int
    zscore: float
    is_spike: bool


@dataclass(frozen=True, slots=True)
class DlqRate:
    """The dead-letter rate over the recent past, oldest interval first."""

    bucket_seconds: int
    zscore_threshold: float
    buckets: tuple[DlqBucket, ...]

    @property
    def max_zscore(self) -> float:
        """Largest score of any interval above the typical count."""
        typical = statistics.median(b.count for b in self.buckets) if self.buckets else 0
        return max((b.zscore for b in self.buckets if b.count > typical), default=0.0)

    @property
    def spike(self) -> bool:
        """Whether any interval in the window is a spike."""
        return any(b.is_spike for b in self.buckets)


@dataclass(frozen=True, slots=True)
class SessionLaps:
    """The lap features of one race session.

    Attributes:
        session_id: The session.
        season_year: Its season.
        round_number: Its round.
        session_type: ``R`` or ``SR``.
        features: One row per lap: time relative to the session's median lap,
            and relative to the driver's own median lap.

    """

    session_id: str
    season_year: int
    round_number: int
    session_type: str
    features: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class SessionAnomalies:
    """How unusual the laps of one session are.

    ``score_p50``, ``score_p95`` and ``score_max`` summarise the raw scores;
    larger is more unusual.
    """

    session_id: str
    season_year: int
    round_number: int
    session_type: str
    laps: int
    anomalous_laps: int
    anomalous_share: float
    score_p50: float
    score_p95: float
    score_max: float


@dataclass(frozen=True, slots=True)
class LapAnomalies:
    """Anomalous-lap share of the most recent race sessions, newest first."""

    score_threshold: float
    sessions: tuple[SessionAnomalies, ...]


def score_dlq_rate(
    times: Sequence[datetime],
    now: datetime,
    settings: AnomalySettings,
    detector: Detector,
) -> DlqRate:
    """Count dead letters per interval up to ``now`` and score the series."""
    width = settings.dlq_bucket_seconds
    length = settings.dlq_window_buckets
    first = int(now.timestamp()) // width - length + 1
    counts = [0] * length
    for moment in times:
        index = int(moment.timestamp()) // width - first
        if 0 <= index < length:
            counts[index] += 1
    typical = statistics.median(counts)
    buckets = tuple(
        DlqBucket(
            start=datetime.fromtimestamp((first + i) * width, UTC),
            count=count,
            zscore=scored.score,
            is_spike=scored.score > settings.dlq_zscore_threshold and count > typical,
        )
        for i, (count, scored) in enumerate(
            zip(counts, detector.score([[float(c)] for c in counts]), strict=True)
        )
    )
    return DlqRate(width, settings.dlq_zscore_threshold, buckets)


def score_laps(
    sessions: Sequence[SessionLaps], threshold: float, detector: DetectorFactory
) -> LapAnomalies:
    """Score each session's laps against each other.

    A lap is anomalous when its score exceeds ``threshold``. A new detector is
    made for every session, since what is normal differs between circuits.
    """
    scored = (
        _score_session(session, threshold, detector())
        for session in sessions
        if len(session.features) >= MIN_SESSION_LAPS
    )
    return LapAnomalies(threshold, tuple(scored))


def _score_session(session: SessionLaps, threshold: float, detector: Detector) -> SessionAnomalies:
    scores = sorted(result.score for result in detector.score(session.features))
    anomalous = sum(1 for score in scores if score > threshold)
    return SessionAnomalies(
        session_id=session.session_id,
        season_year=session.season_year,
        round_number=session.round_number,
        session_type=session.session_type,
        laps=len(scores),
        anomalous_laps=anomalous,
        anomalous_share=anomalous / len(scores),
        score_p50=_quantile(scores, 0.50),
        score_p95=_quantile(scores, 0.95),
        score_max=scores[-1],
    )


def _quantile(ordered: Sequence[float], q: float) -> float:
    return ordered[round(q * (len(ordered) - 1))]
