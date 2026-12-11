import resource
import threading
import time
from pathlib import Path

import duckdb
import pytest

from vane_agent.adapters import duckdb_sandbox
from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox
from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.domain.results import QueryResult
from vane_agent.ports.query_engine import QueryEngine
from vane_agent.testing import build_gold_snapshot
from vane_snapshots import SnapshotRef

SLOW = "SELECT sum(hash(a * b)) FROM range(2000000) t1(a), range(2000000) t2(b)"
COUNT_TEMPLATE = "SELECT N AS n, count(*) FROM dim_drivers"
HUGE = "SELECT count(*) FROM (SELECT random() AS r FROM range(300000000) ORDER BY r)"


def run(
    snapshot: SnapshotRef,
    sql: str,
    *,
    max_rows: int = 100,
    timeout: float = 20.0,
    sandbox: DuckDbSandbox | None = None,
) -> QueryResult:
    engine = sandbox or DuckDbSandbox(memory_limit="256MB", threads=2)
    return engine.run(sql, snapshot, timeout_seconds=timeout, max_rows=max_rows)


def failure(snapshot: SnapshotRef, sql: str, **options: float) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        run(snapshot, sql, **options)  # type: ignore[arg-type]  # options are forwarded by name
    return caught.value


def test_the_sandbox_is_a_query_engine() -> None:
    assert isinstance(DuckDbSandbox(), QueryEngine)


def test_rows_columns_and_types_come_back(snapshot: SnapshotRef) -> None:
    result = run(snapshot, "SELECT code, id FROM dim_drivers ORDER BY code LIMIT 2")

    assert result.columns == ("code", "id")
    assert result.types == ("VARCHAR", "VARCHAR")
    assert result.rows == (("ALO", "d5"), ("HAM", "d1"))
    assert result.truncated is False
    assert result.elapsed_ms > 0


def test_decimal_types_keep_their_precision(snapshot: SnapshotRef) -> None:
    result = run(snapshot, "SELECT points FROM mart_race_results LIMIT 1")

    assert result.types == ("DECIMAL(5,2)",)


def test_more_rows_than_the_cap_are_cut_and_flagged(snapshot: SnapshotRef) -> None:
    result = run(snapshot, "SELECT id FROM dim_drivers ORDER BY id", max_rows=4)

    assert len(result.rows) == 4
    assert result.truncated is True


def test_exactly_the_cap_is_not_truncated(snapshot: SnapshotRef) -> None:
    result = run(snapshot, "SELECT id FROM dim_drivers", max_rows=6)

    assert len(result.rows) == 6
    assert result.truncated is False


def test_a_query_with_no_rows_still_has_columns(snapshot: SnapshotRef) -> None:
    result = run(snapshot, "SELECT id, code FROM dim_drivers WHERE 1 = 0")

    assert result.columns == ("id", "code")
    assert result.rows == ()
    assert result.truncated is False


def test_a_huge_result_is_never_materialised(snapshot: SnapshotRef) -> None:
    before = _peak_mb()

    result = run(snapshot, "SELECT a, repeat('x', 100) FROM range(500000000) t(a)", max_rows=10)

    assert len(result.rows) == 10
    assert result.truncated is True
    assert _peak_mb() - before < 300


@pytest.mark.parametrize(
    ("sql", "kind"),
    [
        ("SELECT nope FROM dim_drivers", ExecutionErrorKind.BINDER),
        ("SELECT * FROM nope", ExecutionErrorKind.BINDER),
        ("SELEC 1", ExecutionErrorKind.SYNTAX),
        ("SELECT * FROM dim_drivers WHERE", ExecutionErrorKind.SYNTAX),
        ("SELECT 'a'::INTEGER", ExecutionErrorKind.OTHER),
        ("SELECT 1 // 0", ExecutionErrorKind.SYNTAX),
    ],
)
def test_engine_failures_are_classified(
    snapshot: SnapshotRef, sql: str, kind: ExecutionErrorKind
) -> None:
    error = failure(snapshot, sql)

    assert error.kind is kind
    assert error.message


def test_a_binder_error_tells_the_model_what_to_fix(snapshot: SnapshotRef) -> None:
    assert "nope" in failure(snapshot, "SELECT nope FROM dim_drivers").message


def test_error_messages_never_carry_the_snapshot_path_or_run_too_long(
    snapshot: SnapshotRef,
) -> None:
    message = failure(snapshot, "SELECT * FROM nope").message

    assert str(snapshot.database_path.parent) not in message
    assert len(message) <= 600


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "CREATE TEMP TABLE t AS SELECT 1",
        "SET VARIABLE v = 1",
        "SET threads = 1",
        "PRAGMA database_list",
        "EXPLAIN SELECT 1",
        "COPY (SELECT 1) TO 'x.csv'",
        "ATTACH 'x.db'",
        "",
        "   ",
    ],
)
def test_only_one_select_statement_may_run(snapshot: SnapshotRef, sql: str) -> None:
    error = failure(snapshot, sql)

    assert error.kind is ExecutionErrorKind.OTHER
    assert "single SELECT" in error.message


def test_a_missing_snapshot_file_is_an_execution_error(tmp_path: Path) -> None:
    ref = build_gold_snapshot(tmp_path)
    ref.database_path.unlink()

    assert failure(ref, "SELECT 1").kind is ExecutionErrorKind.OTHER


@pytest.mark.parametrize(
    ("max_rows", "timeout"), [(0, 1.0), (-1, 1.0), (1, 0.0), (1, -1.0), (1, float("nan"))]
)
def test_nonsensical_limits_are_a_programming_error(
    snapshot: SnapshotRef, max_rows: int, timeout: float
) -> None:
    with pytest.raises(ValueError, match="positive"):
        run(snapshot, "SELECT 1", max_rows=max_rows, timeout=timeout)


def test_a_long_cross_join_is_interrupted_at_the_timeout(snapshot: SnapshotRef) -> None:
    started = time.monotonic()

    error = failure(snapshot, SLOW, timeout=0.5)

    assert error.kind is ExecutionErrorKind.TIMEOUT
    assert time.monotonic() - started < 5.0
    assert "0.5" in error.message


def test_a_timeout_leaves_no_thread_and_no_open_connection(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[duckdb.DuckDBPyConnection] = []
    real_connect = duckdb.connect

    def recording_connect(*args: object, **kwargs: object) -> duckdb.DuckDBPyConnection:
        connection = real_connect(*args, **kwargs)  # type: ignore[call-overload]  # forwarded verbatim
        opened.append(connection)
        return connection

    monkeypatch.setattr(duckdb, "connect", recording_connect)
    threads_before = set(threading.enumerate())

    failure(snapshot, SLOW, timeout=0.3)

    assert set(threading.enumerate()) == threads_before
    assert len(opened) == 1
    with pytest.raises(duckdb.ConnectionException):
        opened[0].execute("SELECT 1")


def test_a_finished_query_leaves_no_thread_and_no_open_connection(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[duckdb.DuckDBPyConnection] = []
    real_connect = duckdb.connect

    def recording_connect(*args: object, **kwargs: object) -> duckdb.DuckDBPyConnection:
        connection = real_connect(*args, **kwargs)  # type: ignore[call-overload]  # forwarded verbatim
        opened.append(connection)
        return connection

    monkeypatch.setattr(duckdb, "connect", recording_connect)
    threads_before = set(threading.enumerate())

    run(snapshot, "SELECT 1")
    failure(snapshot, "SELECT nope")

    assert set(threading.enumerate()) == threads_before
    assert len(opened) == 2
    for connection in opened:
        with pytest.raises(duckdb.ConnectionException):
            connection.execute("SELECT 1")


def test_a_query_that_needs_far_more_memory_than_the_limit_fails_without_taking_it(
    snapshot: SnapshotRef,
) -> None:
    sandbox = DuckDbSandbox(memory_limit="64MB", threads=2)
    run(snapshot, "SELECT 1", sandbox=sandbox)
    before = _peak_mb()

    error = failure_with(sandbox, snapshot, HUGE)

    assert error.kind is ExecutionErrorKind.MEMORY
    assert _peak_mb() - before < 400


def test_the_memory_limit_applies_to_each_query_separately(snapshot: SnapshotRef) -> None:
    sandbox = DuckDbSandbox(memory_limit="64MB", threads=1)

    assert failure_with(sandbox, snapshot, HUGE).kind is ExecutionErrorKind.MEMORY
    assert run(snapshot, "SELECT count(*) FROM dim_drivers", sandbox=sandbox).rows == ((6,),)


def test_a_snapshot_deleted_while_the_query_runs_does_not_disturb_it(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_connect = duckdb.connect

    def connect_then_prune(*args: object, **kwargs: object) -> duckdb.DuckDBPyConnection:
        connection = real_connect(*args, **kwargs)  # type: ignore[call-overload]  # forwarded verbatim
        snapshot.database_path.unlink()
        return connection

    monkeypatch.setattr(duckdb, "connect", connect_then_prune)

    result = run(snapshot, "SELECT count(*) FROM mart_race_results")

    assert result.rows == ((18,),)


def test_concurrent_queries_do_not_interfere(snapshot: SnapshotRef) -> None:
    results: dict[int, QueryResult] = {}

    def worker(number: int) -> None:
        results[number] = run(snapshot, COUNT_TEMPLATE.replace("N", str(number)))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert {n: r.rows for n, r in results.items()} == {n: ((n, 6),) for n in range(6)}


def test_a_worker_that_will_not_stop_is_reported_as_a_timeout_anyway(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()

    class Stubborn:
        def __init__(self) -> None:
            self.closed = False

        def execute(self, sql: str) -> "Stubborn":
            if sql.startswith("SELECT stubborn"):
                release.wait(10)
            return self

        def extract_statements(self, _sql: str) -> list[object]:
            return [type("S", (), {"type": duckdb.StatementType.SELECT})()]

        def interrupt(self) -> None:
            pass

        def close(self) -> None:
            self.closed = True

    stubborn = Stubborn()
    monkeypatch.setattr(duckdb_sandbox, "open_sandbox_connection", lambda *_a, **_k: stubborn)
    sandbox = DuckDbSandbox(grace_seconds=0.2)

    try:
        with pytest.raises(ExecutionError) as caught:
            sandbox.run("SELECT stubborn", snapshot, timeout_seconds=0.2, max_rows=1)
    finally:
        release.set()

    assert caught.value.kind is ExecutionErrorKind.TIMEOUT
    assert "did not stop" in caught.value.message


def failure_with(sandbox: DuckDbSandbox, snapshot: SnapshotRef, sql: str) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        sandbox.run(sql, snapshot, timeout_seconds=30.0, max_rows=10)
    return caught.value


def _peak_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
