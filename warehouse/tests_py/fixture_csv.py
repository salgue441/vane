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


def lap_ms(text: str) -> int:
    """Parse a source lap time such as ``00:01:41.528`` into milliseconds."""
    hours, minutes, seconds = text.split(":")
    whole, _, fraction = seconds.partition(".")
    millis = int((fraction + "000")[:3]) if fraction else 0
    return ((int(hours) * 60 + int(minutes)) * 60 + int(whole)) * 1000 + millis


def best_lap_ms(session_type: str) -> dict[str, int]:
    """Map source driver id to the best positive lap time over sessions of a type."""
    entry_driver = {e["id"]: e["driver"] for e in entries_of(session_type)}
    best: dict[str, int] = {}
    for lap in read_table("lap"):
        driver = entry_driver.get(lap["session_entry_id"])
        if driver and lap["time"] and lap["is_deleted"] != "t":
            best[driver] = min(best.get(driver, 10**12), lap_ms(lap["time"]))
    return best
