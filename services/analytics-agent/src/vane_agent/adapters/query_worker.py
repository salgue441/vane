"""What runs inside a query worker process.

The worker caps its own address space, runs one query through
:class:`~vane_agent.adapters.duckdb_sandbox.DuckDbSandbox` (so every sandbox
setting applies here too), sends back one reply and exits. The cap is the
backstop for memory DuckDB's ``memory_limit`` does not account, such as values
built row by row: an allocation over it fails inside this process only.
"""

import os
import pickle
import resource
from contextlib import suppress
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path

from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox
from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.domain.results import QueryResult
from vane_snapshots import SnapshotRef

_MEGABYTE = 1024 * 1024
_ALLOCATION_FAILURES = (
    "bad_alloc",
    "failed to allocate",
    "allocation failure",
    "cannot allocate",
    "out of memory",
    "can't start new thread",
    "resource temporarily unavailable",
)
_OUT_OF_MEMORY = "the query needed more memory than a query is allowed"


@dataclass(frozen=True, slots=True)
class QueryJob:
    """One query and the limits its worker runs it under.

    Attributes:
        sql: One statement, normally the guard's output.
        snapshot: The snapshot to read.
        timeout_seconds: When the engine interrupts the query.
        max_rows: Most rows to return.
        memory_limit_mb: DuckDB's own memory limit.
        threads: DuckDB worker threads.
        headroom_mb: Address space the worker may map beyond what it has at
            start.
        max_result_bytes: Largest reply the worker sends back.

    """

    sql: str
    snapshot: SnapshotRef
    timeout_seconds: float
    max_rows: int
    memory_limit_mb: int
    threads: int
    headroom_mb: int
    max_result_bytes: int


def worker_main(connection: Connection, job: QueryJob) -> None:
    """Cap this process, run ``job`` and send the reply down ``connection``."""
    _volunteer_for_the_oom_killer()
    out_of_memory = _failure(ExecutionErrorKind.MEMORY, _OUT_OF_MEMORY)
    try:
        cap_address_space(job.headroom_mb * _MEGABYTE)
    except (OSError, ValueError):
        reply = _failure(ExecutionErrorKind.OTHER, "the query worker could not limit its memory")
    else:
        try:
            reply = execute_job(job)
        except MemoryError:
            # Built before the cap, so it can be sent when nothing more can be allocated.
            reply = out_of_memory
    try:
        connection.send_bytes(reply)
    finally:
        connection.close()


def execute_job(job: QueryJob) -> bytes:
    """Run ``job`` in this process and encode the result or the failure."""
    sandbox = DuckDbSandbox(memory_limit=f"{job.memory_limit_mb}MiB", threads=job.threads)
    try:
        result = sandbox.run(
            job.sql, job.snapshot, timeout_seconds=job.timeout_seconds, max_rows=job.max_rows
        )
        reply = pickle.dumps(result)
    except ExecutionError as error:
        return _failure(_kind(error.kind, error.message), error.message)
    except MemoryError:
        return _failure(ExecutionErrorKind.MEMORY, _OUT_OF_MEMORY)
    except Exception as error:
        # The text of an unexpected error may name host paths; only its type goes out.
        kind = _kind(ExecutionErrorKind.OTHER, str(error))
        return _failure(kind, f"the query failed unexpectedly ({type(error).__name__})")
    if len(reply) > job.max_result_bytes:
        return _failure(ExecutionErrorKind.MEMORY, "the result is too large to return")
    return reply


def decode_reply(reply: bytes) -> QueryResult:
    """Turn a worker's reply back into the result, or raise its failure.

    The bytes come from our own worker, which ran SQL and nothing else, so
    unpickling them is not exposed to outside input.

    Raises:
        ExecutionError: The worker reported a failure.

    """
    decoded = pickle.loads(reply)  # noqa: S301 - written by our own worker process
    if isinstance(decoded, QueryResult):
        return decoded
    kind, message = decoded
    raise ExecutionError(ExecutionErrorKind(kind), message)


def cap_address_space(headroom: int) -> None:
    """Limit this process to the address space it has now plus ``headroom`` bytes.

    The cap is relative because what the interpreter and the libraries have
    already mapped differs between machines (about 350 MB with DuckDB loaded).

    Raises:
        OSError: The limit cannot be read or set.

    """
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    wanted = _address_space_in_use() + headroom
    limit = wanted if hard == resource.RLIM_INFINITY else min(wanted, hard)
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def _address_space_in_use() -> int:
    pages = int(Path("/proc/self/statm").read_text(encoding="ascii").split()[0])
    return pages * os.sysconf("SC_PAGE_SIZE")


def _volunteer_for_the_oom_killer() -> None:
    """Ask the kernel to pick this process first if the machine runs out of memory."""
    with suppress(OSError):
        Path("/proc/self/oom_score_adj").write_text("1000", encoding="ascii")


def _kind(reported: ExecutionErrorKind, message: str) -> ExecutionErrorKind:
    text = message.lower()
    if reported is ExecutionErrorKind.OTHER and any(m in text for m in _ALLOCATION_FAILURES):
        return ExecutionErrorKind.MEMORY
    return reported


def _failure(kind: ExecutionErrorKind, message: str) -> bytes:
    return pickle.dumps((kind.value, message))
