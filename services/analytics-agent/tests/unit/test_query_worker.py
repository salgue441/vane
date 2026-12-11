"""The code that runs inside the worker process, exercised in this one."""

import resource

import pytest

from vane_agent.adapters import query_worker
from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox
from vane_agent.adapters.query_worker import (
    QueryJob,
    cap_address_space,
    decode_reply,
    execute_job,
    worker_main,
)
from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_snapshots import SnapshotRef


def job(snapshot: SnapshotRef, sql: str = "SELECT 1 AS one", **overrides: int) -> QueryJob:
    values = {"memory_limit_mb": 128, "threads": 1, "headroom_mb": 512, "max_result_bytes": 10_000}
    return QueryJob(sql, snapshot, 20.0, 10, **(values | overrides))


def failure(reply: bytes) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        decode_reply(reply)
    return caught.value


def test_a_result_survives_the_round_trip(snapshot: SnapshotRef) -> None:
    result = decode_reply(execute_job(job(snapshot)))

    assert (result.columns, result.rows) == (("one",), ((1,),))


def test_an_engine_error_survives_the_round_trip(snapshot: SnapshotRef) -> None:
    error = failure(execute_job(job(snapshot, "SELECT nope FROM dim_drivers")))

    assert error.kind is ExecutionErrorKind.BINDER
    assert "nope" in error.message


def test_a_reply_over_the_size_cap_is_a_memory_error(snapshot: SnapshotRef) -> None:
    reply = execute_job(job(snapshot, "SELECT repeat('x', 20000)"))

    assert failure(reply).kind is ExecutionErrorKind.MEMORY
    assert len(reply) < 10_000


@pytest.mark.parametrize(
    ("raised", "kind"),
    [
        (MemoryError(), ExecutionErrorKind.MEMORY),
        (RuntimeError("can't start new thread"), ExecutionErrorKind.MEMORY),
        (ExecutionError(ExecutionErrorKind.OTHER, "std::bad_alloc"), ExecutionErrorKind.MEMORY),
        (
            ExecutionError(ExecutionErrorKind.OTHER, "Failed to allocate block of 8 bytes"),
            ExecutionErrorKind.MEMORY,
        ),
        (ExecutionError(ExecutionErrorKind.OTHER, "something else"), ExecutionErrorKind.OTHER),
        (RuntimeError("a bug in /srv/secret/path"), ExecutionErrorKind.OTHER),
    ],
)
def test_failures_are_classified(
    snapshot: SnapshotRef,
    monkeypatch: pytest.MonkeyPatch,
    raised: Exception,
    kind: ExecutionErrorKind,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise raised

    monkeypatch.setattr(DuckDbSandbox, "run", fail)

    error = failure(execute_job(job(snapshot)))

    assert error.kind is kind
    assert "/srv/secret" not in error.message


@pytest.mark.parametrize(
    ("hard", "expected"),
    [
        (resource.RLIM_INFINITY, 1000 + 500),
        (1200, 1200),
    ],
)
def test_the_cap_is_what_the_process_uses_plus_the_headroom(
    monkeypatch: pytest.MonkeyPatch, hard: int, expected: int
) -> None:
    applied: list[tuple[int, tuple[int, int]]] = []
    monkeypatch.setattr(query_worker, "_address_space_in_use", lambda: 1000)
    monkeypatch.setattr(resource, "getrlimit", lambda _which: (hard, hard))
    monkeypatch.setattr(resource, "setrlimit", lambda which, to: applied.append((which, to)))

    cap_address_space(500)

    assert applied == [(resource.RLIMIT_AS, (expected, expected))]


def test_the_process_knows_how_much_address_space_it_uses() -> None:
    assert query_worker._address_space_in_use() > 10 * 1024 * 1024


class Pipe:
    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.closed = False

    def send_bytes(self, payload: bytes) -> None:
        self.sent.append(payload)

    def close(self) -> None:
        self.closed = True


def test_the_worker_caps_itself_before_it_runs_the_query(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    monkeypatch.setattr(query_worker, "cap_address_space", lambda size: events.append(f"{size}"))
    monkeypatch.setattr(query_worker, "_volunteer_for_the_oom_killer", lambda: None)
    pipe = Pipe()

    worker_main(pipe, job(snapshot))  # type: ignore[arg-type]  # only these two methods are used

    assert events == [str(512 * 1024 * 1024)]
    assert decode_reply(pipe.sent[0]).rows == ((1,),)
    assert pipe.closed


def test_a_worker_that_cannot_cap_itself_runs_nothing(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_size: int) -> None:
        raise OSError("not permitted")

    monkeypatch.setattr(query_worker, "cap_address_space", refuse)
    monkeypatch.setattr(query_worker, "_volunteer_for_the_oom_killer", lambda: None)
    monkeypatch.setattr(query_worker, "execute_job", lambda _job: pytest.fail("ran uncapped"))
    pipe = Pipe()

    worker_main(pipe, job(snapshot))  # type: ignore[arg-type]  # only these two methods are used

    assert failure(pipe.sent[0]).kind is ExecutionErrorKind.OTHER


def test_a_reply_is_sent_even_when_nothing_more_can_be_allocated(
    snapshot: SnapshotRef, monkeypatch: pytest.MonkeyPatch
) -> None:
    def exhaust(_job: QueryJob) -> bytes:
        raise MemoryError

    monkeypatch.setattr(query_worker, "cap_address_space", lambda _size: None)
    monkeypatch.setattr(query_worker, "_volunteer_for_the_oom_killer", lambda: None)
    monkeypatch.setattr(query_worker, "execute_job", exhaust)
    pipe = Pipe()

    worker_main(pipe, job(snapshot))  # type: ignore[arg-type]  # only these two methods are used

    assert failure(pipe.sent[0]).kind is ExecutionErrorKind.MEMORY
