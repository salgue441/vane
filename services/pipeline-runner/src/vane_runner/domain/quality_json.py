"""How the quality scores appear in ``health.json``."""

from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from vane_runner.domain.anomaly import DlqBucket, DlqRate, LapAnomalies, SessionAnomalies

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def format_time(moment: datetime) -> str:
    """Return a moment as UTC to the second."""
    return moment.astimezone(UTC).strftime(TIME_FORMAT)


def parse_time(text: str) -> datetime:
    """Read what ``format_time`` writes."""
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=UTC)


def dlq_rate_to_json(rate: DlqRate | None) -> dict[str, Any] | None:
    """Convert the dead-letter series, with its summary."""
    if rate is None:
        return None
    return {
        "bucket_seconds": rate.bucket_seconds,
        "zscore_threshold": rate.zscore_threshold,
        "max_zscore": rate.max_zscore,
        "spike": rate.spike,
        "series": [{**asdict(b), "start": format_time(b.start)} for b in rate.buckets],
    }


def dlq_rate_from_json(raw: Mapping[str, Any] | None) -> DlqRate | None:
    """Read a stored dead-letter series."""
    if raw is None:
        return None
    buckets = tuple(DlqBucket(**{**b, "start": parse_time(b["start"])}) for b in raw["series"])
    return DlqRate(int(raw["bucket_seconds"]), float(raw["zscore_threshold"]), buckets)


def lap_anomalies_to_json(anomalies: LapAnomalies | None) -> dict[str, Any] | None:
    """Convert the per-session lap scores."""
    if anomalies is None:
        return None
    return {
        "score_threshold": anomalies.score_threshold,
        "sessions": [asdict(session) for session in anomalies.sessions],
    }


def lap_anomalies_from_json(raw: Mapping[str, Any] | None) -> LapAnomalies | None:
    """Read stored lap scores."""
    if raw is None:
        return None
    sessions = tuple(SessionAnomalies(**session) for session in raw["sessions"])
    return LapAnomalies(float(raw["score_threshold"]), sessions)
