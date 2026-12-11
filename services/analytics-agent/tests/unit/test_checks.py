from datetime import UTC, datetime, timedelta

import pytest

from vane_agent.domain.answer import Caveat
from vane_agent.domain.checks import health_caveats, result_caveats
from vane_agent.domain.results import QueryResult
from vane_snapshots.health import Attempt, AttemptStatus, DlqRate, Health, Success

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
def test_suspicious_results_get_a_caveat(given: QueryResult, expected: tuple[Caveat, ...]) -> None:
    assert result_caveats(given, enforced_limit=3) == expected


def health(
    *,
    age: timedelta = timedelta(minutes=1),
    status: AttemptStatus = AttemptStatus.SUCCESS,
    zscore: float | None = 0.0,
    published: bool = True,
) -> Health:
    finished = NOW - age
    return Health(
        Attempt("r", status, finished, None),
        Success("r", finished) if published else None,
        {"dim_drivers": 100},
        {"schema": 40},
        None if zscore is None else DlqRate(max_zscore=zscore, spike=zscore > 3.5),
    )


def caveats(record: Health | None, max_dlq_zscore: float = 3.5) -> tuple[Caveat, ...]:
    return health_caveats(record, now=NOW, stale_after_seconds=900, max_dlq_zscore=max_dlq_zscore)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (health(), ()),
        (None, (Caveat.NO_SNAPSHOT_HEALTH,)),
        (health(age=timedelta(hours=1)), (Caveat.STALE_DATA,)),
        (health(published=False), (Caveat.STALE_DATA,)),
        (health(status=AttemptStatus.FAILED), (Caveat.LAST_RUN_FAILED,)),
        (health(zscore=8.0), (Caveat.DLQ_ANOMALY,)),
        (health(zscore=3.5), ()),
        (health(zscore=None), ()),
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


def test_the_reader_chooses_how_unusual_the_dead_letters_must_be() -> None:
    assert caveats(health(zscore=5.0), max_dlq_zscore=10.0) == ()
    assert caveats(health(zscore=2.0), max_dlq_zscore=1.0) == (Caveat.DLQ_ANOMALY,)
