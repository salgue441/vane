"""What the guard allows must run in the sandbox, and give the answer the original gives."""

from pathlib import Path

import duckdb
import pytest

from vane_agent.adapters.duckdb_sandbox import DuckDbSandbox
from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.testing import read_sql_corpus
from vane_snapshots import SnapshotRef

REALISTIC = read_sql_corpus(Path(__file__).parent / "corpus" / "realistic_sql.txt")


@pytest.mark.parametrize("sql", REALISTIC, ids=[f"{n:02d}" for n in range(len(REALISTIC))])
def test_guarded_queries_run_in_the_sandbox_with_the_same_rows(
    sql: str, catalog: Catalog, snapshot: SnapshotRef
) -> None:
    guarded = guard(sql, catalog, default_limit=500, max_limit=500, max_nodes=2000)
    assert guarded.sql is not None, guarded.violations

    result = DuckDbSandbox(memory_limit="128MB", threads=2).run(
        guarded.sql, snapshot, timeout_seconds=10, max_rows=500
    )

    with duckdb.connect(str(snapshot.database_path), read_only=True) as direct:
        expected = direct.execute(sql).fetchall()
    assert list(result.rows) == [tuple(row) for row in expected][:500]
    assert result.truncated is False
