"""Extract one race weekend from the Jolpica CSV dump into a small fixture.

The output uses the dump's own CSV format and file names, restricted to the
rows one weekend needs, so the replayer reads it exactly like the real dump.

Usage:
    python extract_weekend.py DUMP_DIR OUT_DIR YEAR ROUND
"""

import csv
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

type Row = Mapping[str, str]

TABLES = (
    "circuit",
    "driver",
    "team",
    "teamdriver",
    "season",
    "round",
    "roundentry",
    "session",
    "sessionentry",
    "lap",
    "pitstop",
    "driverchampionship",
    "teamchampionship",
)


def _path(directory: Path, table: str) -> Path:
    return directory / f"formula_one_{table}.csv"


def _read(directory: Path, table: str) -> Iterator[Row]:
    with _path(directory, table).open(newline="", encoding="utf-8") as source:
        yield from csv.DictReader(source)


def _header(directory: Path, table: str) -> list[str]:
    with _path(directory, table).open(newline="", encoding="utf-8") as source:
        return next(csv.reader(source))


def _ids(rows: list[Row], column: str) -> set[str]:
    return {row[column] for row in rows}


def _select(directory: Path, table: str, keep: Callable[[Row], bool]) -> list[Row]:
    return [row for row in _read(directory, table) if keep(row)]


def _find_round(directory: Path, year: int, number: int) -> Row:
    seasons = _select(directory, "season", lambda row: row["year"] == str(year))
    rounds = _select(
        directory,
        "round",
        lambda row: row["number"] == str(number) and row["season_id"] in _ids(seasons, "id"),
    )
    if not seasons or not rounds:
        raise LookupError(f"no round {number} in season {year}")
    return rounds[0]


def _write(directory: Path, table: str, rows: list[Row], header: list[str]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with _path(directory, table).open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _weekend_rows(directory: Path, year: int, number: int) -> dict[str, list[Row]]:
    chosen = _find_round(directory, year, number)
    out: dict[str, list[Row]] = {"round": [chosen]}
    out["season"] = _select(directory, "season", lambda r: r["id"] == chosen["season_id"])
    out["circuit"] = _select(directory, "circuit", lambda r: r["id"] == chosen["circuit_id"])
    out["session"] = _select(directory, "session", lambda r: r["round_id"] == chosen["id"])
    sessions = _ids(out["session"], "id")
    out["sessionentry"] = _select(directory, "sessionentry", lambda r: r["session_id"] in sessions)
    entries = _ids(out["sessionentry"], "id")
    out["lap"] = _select(directory, "lap", lambda r: r["session_entry_id"] in entries)
    out["pitstop"] = _select(directory, "pitstop", lambda r: r["session_entry_id"] in entries)
    out["driverchampionship"] = _select(
        directory, "driverchampionship", lambda r: r["session_id"] in sessions
    )
    out["teamchampionship"] = _select(
        directory, "teamchampionship", lambda r: r["session_id"] in sessions
    )
    return out


def _people_rows(directory: Path, rows: dict[str, list[Row]]) -> None:
    round_id = rows["round"][0]["id"]
    rows["roundentry"] = _select(directory, "roundentry", lambda r: r["round_id"] == round_id)
    team_drivers = _ids(rows["roundentry"], "team_driver_id")
    rows["teamdriver"] = _select(directory, "teamdriver", lambda r: r["id"] in team_drivers)
    drivers = _ids(rows["teamdriver"], "driver_id") | _ids(rows["driverchampionship"], "driver_id")
    teams = _ids(rows["teamdriver"], "team_id") | _ids(rows["teamchampionship"], "team_id")
    rows["driver"] = _select(directory, "driver", lambda r: r["id"] in drivers)
    rows["team"] = _select(directory, "team", lambda r: r["id"] in teams)


def extract(dump_dir: Path, out_dir: Path, *, year: int, round_number: int) -> dict[str, int]:
    """Write the rows of one race weekend, with their references, to ``out_dir``.

    Args:
        dump_dir: Directory holding the dump's CSV files.
        out_dir: Directory to write the trimmed CSV files to.
        year: Season year of the weekend.
        round_number: Round number within the season.

    Returns:
        The number of rows written per table.

    Raises:
        LookupError: the season or round does not exist in the dump.

    """
    rows = _weekend_rows(dump_dir, year, round_number)
    _people_rows(dump_dir, rows)
    for table in TABLES:
        _write(out_dir, table, rows[table], _header(dump_dir, table))
    return {table: len(rows[table]) for table in TABLES}


def main(argv: list[str]) -> int:
    """Run the extraction from the command line."""
    dump_dir, out_dir, year, round_number = argv
    counts = extract(Path(dump_dir), Path(out_dir), year=int(year), round_number=int(round_number))
    for table, count in counts.items():
        print(f"{table}: {count}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
