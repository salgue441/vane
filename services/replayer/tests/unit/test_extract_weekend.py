import csv
import importlib.util
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "extract_weekend.py"

type Table = tuple[Sequence[str], Sequence[Sequence[str]]]


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("extract_weekend", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_dump(directory: Path, tables: Mapping[str, Table]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, (header, rows) in tables.items():
        with (directory / f"formula_one_{name}.csv").open("w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out)
            writer.writerow(header)
            writer.writerows(rows)


def read_rows(directory: Path, name: str) -> list[dict[str, str]]:
    with (directory / f"formula_one_{name}.csv").open(newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source))


def mini_dump() -> dict[str, Table]:
    return {
        "circuit": (["id", "api_id", "name"], [["1", "c1", "A"], ["2", "c2", "B"]]),
        "driver": (["id", "api_id"], [["1", "d1"], ["2", "d2"], ["3", "d3"], ["4", "d4"]]),
        "team": (["id", "api_id"], [["1", "t1"], ["2", "t2"], ["3", "t3"]]),
        "teamdriver": (
            ["id", "api_id", "driver_id", "season_id", "team_id"],
            [["1", "td1", "1", "1", "1"], ["2", "td2", "2", "1", "2"], ["3", "td3", "3", "2", "3"]],
        ),
        "season": (["id", "api_id", "year"], [["1", "s1", "2024"], ["2", "s2", "2023"]]),
        "round": (
            ["id", "api_id", "circuit_id", "number", "season_id"],
            [["1", "r1", "1", "5", "1"], ["2", "r2", "2", "6", "1"], ["3", "r3", "1", "5", "2"]],
        ),
        "roundentry": (
            ["id", "api_id", "round_id", "team_driver_id"],
            [["1", "re1", "1", "1"], ["2", "re2", "1", "2"], ["3", "re3", "2", "1"]],
        ),
        "session": (
            ["id", "api_id", "round_id", "type"],
            [["1", "ss1", "1", "R"], ["2", "ss2", "2", "R"]],
        ),
        "sessionentry": (
            ["id", "api_id", "round_entry_id", "session_id"],
            [["1", "e1", "1", "1"], ["2", "e2", "2", "1"], ["3", "e3", "3", "2"]],
        ),
        "lap": (
            ["id", "api_id", "session_entry_id", "number"],
            [["1", "l1", "1", "1"], ["2", "l2", "3", "1"], ["3", "l3", "2", "1"]],
        ),
        "pitstop": (
            ["id", "api_id", "session_entry_id", "lap_id"],
            [["1", "p1", "1", "1"], ["2", "p2", "3", "2"]],
        ),
        "driverchampionship": (
            ["id", "driver_id", "session_id"],
            [["1", "1", "1"], ["2", "4", "1"], ["3", "1", "2"]],
        ),
        "teamchampionship": (["id", "team_id", "session_id"], [["1", "1", "1"], ["2", "3", "1"]]),
    }


def test_extracts_only_the_selected_round_and_what_it_references(tmp_path: Path) -> None:
    dump, out = tmp_path / "dump", tmp_path / "out"
    write_dump(dump, mini_dump())

    counts = load_script().extract(dump, out, year=2024, round_number=5)

    assert [r["id"] for r in read_rows(out, "round")] == ["1"]
    assert [r["id"] for r in read_rows(out, "season")] == ["1"]
    assert [r["id"] for r in read_rows(out, "circuit")] == ["1"]
    assert [r["id"] for r in read_rows(out, "session")] == ["1"]
    assert [r["id"] for r in read_rows(out, "sessionentry")] == ["1", "2"]
    assert [r["id"] for r in read_rows(out, "roundentry")] == ["1", "2"]
    assert [r["id"] for r in read_rows(out, "teamdriver")] == ["1", "2"]
    assert [r["id"] for r in read_rows(out, "lap")] == ["1", "3"]
    assert [r["id"] for r in read_rows(out, "pitstop")] == ["1"]
    assert counts["lap"] == 2


def test_keeps_drivers_and_teams_referenced_only_by_standings(tmp_path: Path) -> None:
    dump, out = tmp_path / "dump", tmp_path / "out"
    write_dump(dump, mini_dump())

    load_script().extract(dump, out, year=2024, round_number=5)

    assert [r["id"] for r in read_rows(out, "driver")] == ["1", "2", "4"]
    assert [r["id"] for r in read_rows(out, "team")] == ["1", "2", "3"]
    assert [r["id"] for r in read_rows(out, "driverchampionship")] == ["1", "2"]


def test_unknown_round_is_an_error(tmp_path: Path) -> None:
    dump = tmp_path / "dump"
    write_dump(dump, mini_dump())
    module = load_script()

    with pytest.raises(LookupError, match="2024"):
        module.extract(dump, tmp_path / "out", year=2024, round_number=99)


def test_main_extracts_from_command_line_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dump, out = tmp_path / "dump", tmp_path / "out"
    write_dump(dump, mini_dump())

    status = load_script().main([str(dump), str(out), "2024", "5"])

    assert status == 0
    assert "lap: 2" in capsys.readouterr().out
