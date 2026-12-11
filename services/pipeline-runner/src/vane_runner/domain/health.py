"""The health record the runner publishes after every attempt."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from vane_runner.domain.anomaly import DlqRate, LapAnomalies
from vane_runner.domain.quality_json import (
    dlq_rate_from_json,
    dlq_rate_to_json,
    format_time,
    lap_anomalies_from_json,
    lap_anomalies_to_json,
    parse_time,
)


class AttemptStatus(StrEnum):
    """Outcome of one cycle."""

    SUCCESS = "success"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Attempt:
    """The most recent cycle, successful or not.

    Attributes:
        run_id: Identifier of the cycle.
        status: Whether the cycle published a snapshot.
        finished_at: When the cycle ended, timezone-aware.
        error: Why the cycle failed; ``None`` on success.

    """

    run_id: str
    status: AttemptStatus
    finished_at: datetime
    error: str | None


@dataclass(frozen=True, slots=True)
class Success:
    """The most recent cycle that published a snapshot."""

    run_id: str
    finished_at: datetime


@dataclass(frozen=True, slots=True)
class Quality:
    """Data-quality scores; ``None`` where none has been computed yet.

    Attributes:
        dlq_rate: Dead letters per interval and how unusual each is.
        lap_anomalies: Anomalous-lap share per session of the published snapshot.

    """

    dlq_rate: DlqRate | None = None
    lap_anomalies: LapAnomalies | None = None


@dataclass(frozen=True, slots=True)
class Health:
    """What ``health.json`` says.

    Attributes:
        last_attempt: The latest cycle.
        last_success: The latest cycle that published; ``None`` until one has.
        row_counts: Rows per Gold model in the latest published snapshot.
        dlq_counts: Dead-letter records by reason.
        quality: Anomaly scores, raw and judged.

    """

    last_attempt: Attempt
    last_success: Success | None
    row_counts: Mapping[str, int]
    dlq_counts: Mapping[str, int]
    quality: Quality = Quality()


def next_health(
    previous: Health | None,
    attempt: Attempt,
    row_counts: Mapping[str, int] | None,
    dlq_counts: Mapping[str, int],
    quality: Quality = Quality(),
) -> Health:
    """Fold one attempt into the previous health record.

    A failed attempt keeps ``last_success`` and ``row_counts`` of the
    previous record, because they describe the snapshot that is still
    published. A score that was not computed this time also keeps its
    previous value.

    Args:
        previous: The record read before this attempt, if any.
        attempt: The attempt that just finished.
        row_counts: Gold row counts when the attempt succeeded.
        dlq_counts: Current dead-letter counts by reason.
        quality: The scores computed during this attempt.

    Returns:
        The record to write.

    """
    before = previous.quality if previous else Quality()
    merged = Quality(
        quality.dlq_rate or before.dlq_rate,
        quality.lap_anomalies or before.lap_anomalies,
    )
    if attempt.status is AttemptStatus.SUCCESS:
        return Health(
            attempt,
            Success(attempt.run_id, attempt.finished_at),
            dict(row_counts or {}),
            dlq_counts,
            merged,
        )
    kept_success = previous.last_success if previous else None
    kept_counts = previous.row_counts if previous else {}
    return Health(attempt, kept_success, kept_counts, dlq_counts, merged)


def health_to_json(health: Health) -> dict[str, Any]:
    """Convert a record to the documented ``health.json`` document."""
    attempt = health.last_attempt
    success = health.last_success
    return {
        "last_attempt": {
            "run_id": attempt.run_id,
            "status": attempt.status.value,
            "finished_at": format_time(attempt.finished_at),
            "error": attempt.error,
        },
        "last_success": None
        if success is None
        else {"run_id": success.run_id, "finished_at": format_time(success.finished_at)},
        "row_counts": dict(health.row_counts),
        "dlq_counts": dict(health.dlq_counts),
        "dlq_rate": dlq_rate_to_json(health.quality.dlq_rate),
        "lap_anomalies": lap_anomalies_to_json(health.quality.lap_anomalies),
    }


def health_from_json(document: object) -> Health:
    """Parse a ``health.json`` document.

    Raises:
        ValueError: The document does not have the documented shape.

    """
    try:
        return _parse(document)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ValueError(f"malformed health document: {error}") from error


def _parse(document: Any) -> Health:  # noqa: ANN401 - a parsed JSON value of unknown shape
    raw = document["last_attempt"]
    attempt = Attempt(
        str(raw["run_id"]),
        AttemptStatus(raw["status"]),
        parse_time(raw["finished_at"]),
        raw["error"],
    )
    success = document["last_success"]
    return Health(
        attempt,
        None
        if success is None
        else Success(str(success["run_id"]), parse_time(success["finished_at"])),
        _parse_counts(document["row_counts"]),
        _parse_counts(document["dlq_counts"]),
        Quality(
            dlq_rate_from_json(document.get("dlq_rate")),
            lap_anomalies_from_json(document.get("lap_anomalies")),
        ),
    )


def _parse_counts(raw: Mapping[str, Any]) -> dict[str, int]:
    return {str(key): int(value) for key, value in raw.items()}
