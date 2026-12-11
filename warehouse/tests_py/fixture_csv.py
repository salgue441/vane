"""Reads the committed weekend fixture directly, as the oracle for expectations."""

import csv
from pathlib import Path
from typing import Any

from warehouse.tests_py.paths import FIXTURE_DIR


def read_table(name: str, directory: Path = FIXTURE_DIR) -> list[dict[str, str]]:
    """Return the rows of ``formula_one_<name>.csv``."""
    with (directory / f"formula_one_{name}.csv").open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def driver_names() -> dict[str, str]:
    """Map source driver id to ``forename surname``."""
    return {r["id"]: f"{r['forename']} {r['surname']}" for r in read_table("driver")}


def entries_of(session_type: str) -> list[dict[str, Any]]:
    """Return fixture entries of the sessions of a type, with the source driver id as ``driver``."""
    sessions = {r["id"] for r in read_table("session") if r["type"] == session_type}
    team_drivers = {r["id"]: r["driver_id"] for r in read_table("teamdriver")}
    round_entries = {r["id"]: r["team_driver_id"] for r in read_table("roundentry")}
    return [
        {**entry, "driver": team_drivers[round_entries[entry["round_entry_id"]]]}
        for entry in read_table("sessionentry")
        if entry["session_id"] in sessions
    ]
