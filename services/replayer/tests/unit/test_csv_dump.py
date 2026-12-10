from pathlib import Path

import pytest

from vane_replayer.adapters.csv_dump import CsvDumpReader
from vane_replayer.domain.source import SourceTable

FIXTURE = Path(__file__).parents[1] / "fixtures" / "weekend"


def test_reads_rows_keyed_by_column() -> None:
    reader = CsvDumpReader(FIXTURE)

    rows = list(reader.rows(SourceTable.ROUND))

    assert len(rows) == 1
    assert rows[0]["name"] == "Chinese Grand Prix"
    assert rows[0]["is_cancelled"] == "f"


def test_every_call_starts_a_new_pass() -> None:
    reader = CsvDumpReader(FIXTURE)

    assert len(list(reader.rows(SourceTable.SESSION))) == len(
        list(reader.rows(SourceTable.SESSION))
    )
    assert len(list(reader.rows(SourceTable.SESSION))) == 9


def test_missing_table_is_reported_with_its_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"formula_one_lap\.csv"):
        next(CsvDumpReader(tmp_path).rows(SourceTable.LAP))
