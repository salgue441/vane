"""Deterministic checks on a result and on the pipeline that produced the data."""

from datetime import datetime

from vane_agent.domain.answer import Caveat
from vane_agent.domain.results import QueryResult
from vane_snapshots.health import AttemptStatus, Health


def result_caveats(result: QueryResult, *, enforced_limit: int) -> tuple[Caveat, ...]:
    """Flag a result that is valid but suspicious.

    Args:
        result: What the query returned.
        enforced_limit: The row limit applied to queries; a result that
            reaches it may be incomplete.

    Returns:
        The caveats that apply.

    """
    if not result.rows:
        return (Caveat.EMPTY_RESULT,)
    if len(result.rows) == 1 and all(value is None for value in result.rows[0]):
        return (Caveat.ALL_NULL_AGGREGATE,)
    if result.truncated or len(result.rows) >= enforced_limit:
        return (Caveat.RESULT_TRUNCATED,)
    return ()


def health_caveats(
    health: Health | None,
    *,
    now: datetime,
    stale_after_seconds: float,
    max_dead_letter_ratio: float,
) -> tuple[Caveat, ...]:
    """Flag data that may be old or incomplete.

    Args:
        health: The pipeline's health record, if it left a readable one.
        now: The current time, timezone-aware.
        stale_after_seconds: Age of the last publish beyond which data is stale.
        max_dead_letter_ratio: Rejected events per published row beyond which
            the data is suspect.

    Returns:
        The caveats that apply.

    """
    if health is None:
        return (Caveat.NO_SNAPSHOT_HEALTH,)
    found: list[Caveat] = []
    success = health.last_success
    if success is None or (now - success.finished_at).total_seconds() > stale_after_seconds:
        found.append(Caveat.STALE_DATA)
    if health.last_attempt.status is AttemptStatus.FAILED:
        found.append(Caveat.LAST_RUN_FAILED)
    dead = sum(health.dlq_counts.values())
    if dead > max_dead_letter_ratio * max(sum(health.row_counts.values()), 1):
        found.append(Caveat.DLQ_ANOMALY)
    return tuple(found)
