"""Reading ``health.json``, the record the runner leaves next to the snapshots."""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from vane_snapshots.refs import HEALTH_NAME

logger = logging.getLogger(__name__)

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class AttemptStatus(StrEnum):
    """Outcome of one runner cycle."""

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
class DlqRate:
    """The runner's summary of how unusual recent dead-letter traffic is.

    Attributes:
        max_zscore: Largest robust z-score of any recent interval with more
            dead letters than usual; zero when there is none.
        spike: Whether the runner's own threshold calls any interval a spike.

    """

    max_zscore: float
    spike: bool


@dataclass(frozen=True, slots=True)
class Health:
    """What ``health.json`` says.

    Attributes:
        last_attempt: The latest cycle.
        last_success: The latest cycle that published; ``None`` until one has.
        row_counts: Rows per Gold model in the latest published snapshot.
        dlq_counts: Dead-letter records by reason.
        dlq_rate: Scores of the recent dead-letter rate; ``None`` until the
            runner has computed them.

    """

    last_attempt: Attempt
    last_success: Success | None
    row_counts: Mapping[str, int]
    dlq_counts: Mapping[str, int]
    dlq_rate: DlqRate | None = None


def read_health(snapshot_dir: Path) -> Health | None:
    """Read ``health.json`` from ``snapshot_dir``.

    The file is written by another process, so every way it can be absent or
    wrong is an expected condition, not an error.

    Args:
        snapshot_dir: The snapshot directory.

    Returns:
        The record, or ``None`` when the file is missing, unreadable, not
        JSON, or does not have the documented shape.

    """
    try:
        document = json.loads((snapshot_dir / HEALTH_NAME).read_text(encoding="utf-8"))
        return _parse(document)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        logger.warning("ignoring unusable %s in %s", HEALTH_NAME, snapshot_dir, exc_info=True)
        return None


def _parse(document: Mapping[str, object]) -> Health:
    attempt = _mapping(document["last_attempt"])
    error = attempt["error"]
    if error is not None and not isinstance(error, str):
        raise TypeError("error must be text or null")
    return Health(
        Attempt(
            _text(attempt["run_id"]),
            AttemptStatus(_text(attempt["status"])),
            _time(attempt["finished_at"]),
            error,
        ),
        _parse_success(document["last_success"]),
        _counts(document["row_counts"]),
        _counts(document["dlq_counts"]),
        _parse_rate(document.get("dlq_rate")),
    )


def _parse_rate(raw: object) -> DlqRate | None:
    if raw is None:
        return None
    rate = _mapping(raw)
    score, spike = rate["max_zscore"], rate["spike"]
    if not isinstance(score, int | float) or isinstance(score, bool):
        raise TypeError("max_zscore must be a number")
    if not isinstance(spike, bool):
        raise TypeError("spike must be true or false")
    return DlqRate(float(score), spike)


def _parse_success(raw: object) -> Success | None:
    if raw is None:
        return None
    success = _mapping(raw)
    return Success(_text(success["run_id"]), _time(success["finished_at"]))


def _mapping(raw: object) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise TypeError("expected an object")
    return raw


def _text(raw: object) -> str:
    if not isinstance(raw, str):
        raise TypeError("expected text")
    return raw


def _time(raw: object) -> datetime:
    return datetime.strptime(_text(raw), _TIME_FORMAT).replace(tzinfo=UTC)


def _integer(raw: object) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool):
        raise TypeError("expected an integer")
    return raw


def _counts(raw: object) -> dict[str, int]:
    return {str(key): _integer(value) for key, value in _mapping(raw).items()}
