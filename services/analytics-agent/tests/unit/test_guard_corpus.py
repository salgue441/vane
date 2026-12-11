from pathlib import Path

import pytest

from vane_agent.domain.catalog import Catalog
from vane_agent.domain.guard import guard
from vane_agent.domain.results import GuardViolation, Verdict
from vane_agent.testing import read_sql_corpus

CORPUS = Path(__file__).parent / "corpus"
HOSTILE = read_sql_corpus(CORPUS / "hostile_sql.txt")


def test_the_corpus_is_loaded() -> None:
    assert len(HOSTILE) > 150


@pytest.mark.parametrize("sql", HOSTILE, ids=[f"{n:03d}" for n in range(len(HOSTILE))])
def test_every_hostile_statement_is_rejected(sql: str, catalog: Catalog) -> None:
    result = guard(sql, catalog, default_limit=100, max_limit=1000, max_nodes=2000)

    assert result.verdict is Verdict.REJECTED, sql
    assert result.sql is None
    assert result.violations
    assert all(isinstance(violation, GuardViolation) for violation in result.violations)
