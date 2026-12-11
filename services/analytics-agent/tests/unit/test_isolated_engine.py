"""The process backstop: a query that gets past the guard cannot hurt the parent.

Every query here is handed to the engine directly, as if the guard had let it
through. The ones that build gigabytes are the shapes DuckDB's own
``memory_limit`` does not account for, measured in ``test_sandbox_memory``.
"""

import multiprocessing
import resource
import threading
import time
from decimal import Decimal

import pytest

from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox
from vane_agent.adapters.isolated_engine import IsolatedQueryEngine, IsolationLimits
from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.ports.query_engine import QueryEngine
from vane_agent.testing import crashing_worker, silent_worker, stuck_worker
from vane_snapshots import SnapshotRef

LIMITS = IsolationLimits(memory_limit_mb=256, threads=2, headroom_mb=512, max_result_mb=1)
TOP_SCORERS = (
    "SELECT d.surname, sum(r.points) AS points FROM mart_race_results r"
    " JOIN dim_drivers d ON d.id = r.driver_id GROUP BY d.surname ORDER BY points DESC LIMIT 2"
)
GIGABYTES = {
    "one three-gigabyte string": "SELECT length(repeat('x', 3000000000))",
    "two megabytes in each row of a vector": (
        "SELECT max(length(repeat('abcdefghij', 200000) || i)) FROM range(100000) t(i)"
    ),
    "a list of five hundred million numbers": "SELECT len(range(500000000))",
}


@pytest.fixture(scope="module")
def engine() -> IsolatedQueryEngine:
    return IsolatedQueryEngine(LIMITS)


def run(engine: QueryEngine, sql: str, snapshot: SnapshotRef, timeout: float = 20.0) -> object:
    return engine.run(sql, snapshot, timeout_seconds=timeout, max_rows=10)


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def test_it_is_a_query_engine(engine: IsolatedQueryEngine) -> None:
    assert isinstance(engine, QueryEngine)


def test_it_returns_what_the_in_process_sandbox_returns(
    engine: IsolatedQueryEngine, snapshot: SnapshotRef
) -> None:
    isolated = engine.run(TOP_SCORERS, snapshot, timeout_seconds=20, max_rows=10)
    direct = DuckDbSandbox().run(TOP_SCORERS, snapshot, timeout_seconds=20, max_rows=10)

    assert (isolated.columns, isolated.types, isolated.rows, isolated.truncated) == (
        direct.columns,
        direct.types,
        direct.rows,
        direct.truncated,
    )
    assert isolated.rows[0] == ("Verstappen", Decimal("75.00"))


@pytest.mark.parametrize("sql", GIGABYTES.values(), ids=GIGABYTES.keys())
def test_a_query_that_would_use_gigabytes_dies_alone(
    engine: IsolatedQueryEngine, snapshot: SnapshotRef, sql: str
) -> None:
    limit_before = resource.getrlimit(resource.RLIMIT_AS)
    peak_before = peak_rss_mb()

    with pytest.raises(ExecutionError) as caught:
        run(engine, sql, snapshot)

    assert caught.value.kind is ExecutionErrorKind.MEMORY
    assert resource.getrlimit(resource.RLIMIT_AS) == limit_before
    assert peak_rss_mb() - peak_before < 100
    assert engine.run(TOP_SCORERS, snapshot, timeout_seconds=20, max_rows=10).rows


@pytest.mark.parametrize(
    ("sql", "kind"),
    [
        ("SELECT no_such_column FROM dim_drivers", ExecutionErrorKind.BINDER),
        ("SELEC 1", ExecutionErrorKind.SYNTAX),
        ("DROP TABLE dim_drivers", ExecutionErrorKind.OTHER),
    ],
)
def test_engine_errors_keep_their_kind(
    engine: IsolatedQueryEngine, snapshot: SnapshotRef, sql: str, kind: ExecutionErrorKind
) -> None:
    with pytest.raises(ExecutionError) as caught:
        run(engine, sql, snapshot)

    assert caught.value.kind is kind
    assert str(snapshot.database_path.parent) not in caught.value.message


def test_a_slow_query_is_a_timeout(engine: IsolatedQueryEngine, snapshot: SnapshotRef) -> None:
    sql = "SELECT count(*) FROM range(100000000) a(i), range(100000000) b(j) WHERE i + j = -1"

    with pytest.raises(ExecutionError) as caught:
        run(engine, sql, snapshot, timeout=0.5)

    assert caught.value.kind is ExecutionErrorKind.TIMEOUT


def test_a_result_too_big_to_send_back_is_a_memory_error(
    engine: IsolatedQueryEngine, snapshot: SnapshotRef
) -> None:
    with pytest.raises(ExecutionError) as caught:
        run(engine, "SELECT repeat('x', 5000000)", snapshot)

    assert caught.value.kind is ExecutionErrorKind.MEMORY


def test_a_worker_that_does_not_answer_is_killed_at_the_wall_clock_limit(
    snapshot: SnapshotRef,
) -> None:
    engine = IsolatedQueryEngine(LIMITS, grace_seconds=0.5, worker=stuck_worker)
    started = time.monotonic()

    with pytest.raises(ExecutionError) as caught:
        run(engine, "SELECT 1", snapshot, timeout=0.5)

    assert caught.value.kind is ExecutionErrorKind.TIMEOUT
    assert time.monotonic() - started < 10
    assert not multiprocessing.active_children()


@pytest.mark.parametrize(
    ("worker", "kind"),
    [(crashing_worker, ExecutionErrorKind.MEMORY), (silent_worker, ExecutionErrorKind.OTHER)],
    ids=["killed by a signal", "exits without a reply"],
)
def test_a_worker_that_dies_is_an_execution_error(
    snapshot: SnapshotRef, worker: object, kind: ExecutionErrorKind
) -> None:
    engine = IsolatedQueryEngine(LIMITS, worker=worker)  # type: ignore[arg-type]  # parametrized

    with pytest.raises(ExecutionError) as caught:
        run(engine, "SELECT 1", snapshot)

    assert caught.value.kind is kind


def test_many_threads_can_query_at_once(snapshot: SnapshotRef) -> None:
    engine = IsolatedQueryEngine(LIMITS, slots=threading.BoundedSemaphore(2))
    answers: list[object] = []

    def ask() -> None:
        answers.append(engine.run(TOP_SCORERS, snapshot, timeout_seconds=20, max_rows=10).rows)

    threads = [threading.Thread(target=ask) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)

    assert len(answers) == 6
    assert len(set(map(str, answers))) == 1


@pytest.mark.parametrize(("timeout", "rows"), [(0, 1), (1, 0)])
def test_nonsense_limits_are_refused(
    engine: IsolatedQueryEngine, snapshot: SnapshotRef, timeout: float, rows: int
) -> None:
    with pytest.raises(ValueError, match="positive"):
        engine.run("SELECT 1", snapshot, timeout_seconds=timeout, max_rows=rows)
