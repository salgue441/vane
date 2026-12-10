"""Dump reader over the CSV files of a Jolpica dump directory."""

import csv
from collections.abc import Iterator
from pathlib import Path

from vane_replayer.domain.source import RawRow, SourceTable


class CsvDumpReader:
    """Reads ``formula_one_<table>.csv`` files from one directory."""

    def __init__(self, directory: Path) -> None:
        """Remember the directory holding the CSV files."""
        self._directory = directory

    def rows(self, table: SourceTable) -> Iterator[RawRow]:
        """Yield the rows of a table, keyed by column name, in file order.

        Raises:
            FileNotFoundError: the table's file is not in the directory.

        """
        path = self._directory / f"formula_one_{table.value}.csv"
        with path.open(newline="", encoding="utf-8") as source:
            yield from csv.DictReader(source)
