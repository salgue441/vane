"""``QueryEngine`` that runs every query in its own short-lived process.

DuckDB's ``memory_limit`` does not account every allocation: a query can build
gigabytes of values row by row without reaching it. The guard refuses the
shapes it knows; this engine is what holds when it does not. Each query runs in
a fresh worker whose address space is capped and which the parent kills at the
wall-clock limit, so the worst a query can do is lose its own process.

Workers come from a ``forkserver``: a helper process, started once and
single-threaded, that has the worker module already imported. Forking from it
is safe however many threads the parent has, and costs a few milliseconds.
"""

import logging
import multiprocessing
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from multiprocessing.connection import Connection
from multiprocessing.context import ForkServerContext, ForkServerProcess
from typing import Any

from vane_agent.adapters.query_worker import QueryJob, decode_reply, worker_main
from vane_agent.domain.errors import ExecutionError, ExecutionErrorKind
from vane_agent.domain.results import QueryResult
from vane_snapshots import SnapshotRef

logger = logging.getLogger(__name__)

_MEGABYTE = 1024 * 1024
_REAP_SECONDS = 5.0

type Worker = Callable[[Connection, QueryJob], None]


@dataclass(frozen=True, slots=True)
class IsolationLimits:
    """What one query may use.

    Attributes:
        memory_limit_mb: DuckDB's own limit; it should be the one that is hit
            first, because it fails cleanly.
        threads: DuckDB worker threads.
        headroom_mb: Address space a worker may map beyond what it starts with.
        max_result_mb: Largest result sent back to the parent.

    """

    memory_limit_mb: int = 256
    threads: int = 2
    headroom_mb: int = 512
    max_result_mb: int = 8


def _forkserver() -> ForkServerContext:
    context = multiprocessing.get_context("forkserver")
    context.set_forkserver_preload(["vane_agent.adapters.query_worker"])
    return context


class IsolatedQueryEngine:
    """Runs each query in a worker process with a memory cap and a deadline."""

    def __init__(
        self,
        limits: IsolationLimits = IsolationLimits(),
        *,
        slots: AbstractContextManager[Any] | None = None,
        grace_seconds: float = 5.0,
        worker: Worker = worker_main,
    ) -> None:
        """Create the engine.

        Args:
            limits: What each query may use.
            slots: Held while a worker runs; pass a shared semaphore to bound
                how many run at once.
            grace_seconds: Time beyond the query's timeout for the worker to
                start and answer before it is killed.
            worker: The function the process runs; replaced in tests.

        """
        self._limits = limits
        self._slots = slots if slots is not None else nullcontext()
        self._grace_seconds = grace_seconds
        self._worker = worker
        self._context = _forkserver()

    def run(
        self,
        sql: str,
        snapshot: SnapshotRef,
        *,
        timeout_seconds: float,
        max_rows: int,
    ) -> QueryResult:
        """Run ``sql`` against ``snapshot`` in a new process.

        Raises:
            ValueError: ``timeout_seconds`` or ``max_rows`` is not positive.
            ExecutionError: The query failed, overran (``TIMEOUT``) or needed
                more memory than allowed (``MEMORY``).

        """
        if not timeout_seconds > 0 or max_rows <= 0:
            raise ValueError("timeout_seconds and max_rows must be positive")
        limits = self._limits
        job = QueryJob(
            sql,
            snapshot,
            timeout_seconds,
            max_rows,
            memory_limit_mb=limits.memory_limit_mb,
            threads=limits.threads,
            headroom_mb=limits.headroom_mb,
            max_result_bytes=limits.max_result_mb * _MEGABYTE,
        )
        with self._slots:
            return decode_reply(self._reply_to(job))

    def _reply_to(self, job: QueryJob) -> bytes:
        receiver, sender = self._context.Pipe(duplex=False)
        process = self._context.Process(
            target=self._worker, args=(sender, job), name="vane-query", daemon=True
        )
        try:
            process.start()
            sender.close()
            if not receiver.poll(job.timeout_seconds + self._grace_seconds):
                logger.error("killing a query worker that overran its deadline")
                raise ExecutionError(
                    ExecutionErrorKind.TIMEOUT,
                    f"the query was stopped after {job.timeout_seconds:g} s",
                )
            try:
                return receiver.recv_bytes()
            except (EOFError, OSError) as error:
                raise _death(process) from error
        finally:
            _reap(process)
            receiver.close()
            sender.close()


def _death(process: ForkServerProcess) -> ExecutionError:
    """Explain a worker that ended without a reply."""
    process.join(_REAP_SECONDS)
    code = process.exitcode
    logger.error("query worker ended without a reply, exit code %s", code)
    if code is not None and code < 0:
        # Killed by a signal: the kernel's out-of-memory killer, or an
        # allocation failure the engine did not survive.
        return ExecutionError(
            ExecutionErrorKind.MEMORY, "the query was killed, most likely for using too much memory"
        )
    return ExecutionError(ExecutionErrorKind.OTHER, "the query worker stopped without a result")


def _reap(process: ForkServerProcess) -> None:
    if process.pid is None:
        return
    process.kill()
    process.join(_REAP_SECONDS)
