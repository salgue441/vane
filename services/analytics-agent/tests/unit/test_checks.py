from datetime import UTC, datetime, timedelta

import pytest

from vane_agent.domain.answer import Caveat
from vane_agent.domain.checks import health_caveats, result_caveats
from vane_agent.domain.results import QueryResult
from vane_snapshots.health import Attempt, AttemptStatus, Health, Success

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def result(*rows: tuple[object, ...], truncated: bool = False) -> QueryResult:
    return QueryResult(("a", "b"), ("INTEGER", "INTEGER"), rows, truncated, 1.0)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (result((1, 2)), ()),
        (result(), (Caveat.EMPTY_RESULT,)),
        (result((None, None)), (Caveat.ALL_NULL_AGGREGATE,)),
        (result((None, 1)), ()),
        (result((None, None), (None, None)), ()),
        (result((1, 2), truncated=True), (Caveat.RESULT_TRUNCATED,)),
        (result((1, 2), (3, 4), (5, 6)), (Caveat.RESULT_TRUNCATED,)),
    ],
    ids=["fine", "empty", "all null", "one null", "two null rows", "cut", "as many as the limit"],
)
def test_suspicious_results_get_a_caveat(
    given: QueryResult, expected: tuple[Caveat, ...]
) -> None:
    assert result_caveats(given, enforced_limit=3) == expected


def health(
    *,
    age: timedelta = timedelta(minutes=1),
    status: AttemptStatus = AttemptStatus.SUCCESS,
    dead: int = 0,
    rows: int = 100,
    published: bool = True,
) -> Health:
    finished = NOW - age
    return Health(
        Attempt("r", status, finished, None),
        Success("r", finished) if published else None,
        {"dim_drivers": rows},
        {"schema": dead},
    )


def caveats(record: Health | None) -> tuple[Caveat, ...]:
    return health_caveats(record, now=NOW, stale_after_seconds=900, max_dead_letter_ratio=0.05)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (health(), ()),
        (None, (Caveat.NO_SNAPSHOT_HEALTH,)),
        (health(age=timedelta(hours=1)), (Caveat.STALE_DATA,)),
        (health(published=False), (Caveat.STALE_DATA,)),
        (health(status=AttemptStatus.FAILED), (Caveat.LAST_RUN_FAILED,)),
        (health(dead=6), (Caveat.DLQ_ANOMALY,)),
        (health(dead=5), ()),
        (health(dead=1, rows=0), (Caveat.DLQ_ANOMALY,)),
        (
            health(age=timedelta(hours=1), status=AttemptStatus.FAILED),
            (Caveat.STALE_DATA, Caveat.LAST_RUN_FAILED),
        ),
    ],
)
def test_the_state_of_the_pipeline_becomes_caveats(
    record: Health | None, expected: tuple[Caveat, ...]
) -> None:
    assert caveats(record) == expected
