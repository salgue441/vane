from typing import Any

import pytest
from pydantic import ValidationError

from vane_replayer.domain.chaos import (
    UNKNOWN_STATUS,
    ChaosSettings,
    Fault,
    drift_target,
    ghost_rows,
)
from vane_replayer.domain.rows import LapRow, SessionEntryRow
from vane_replayer.domain.settings import ReplayerSettings
from vane_replayer.domain.tables import Table
from vane_replayer.testing import make_entry, make_lap, make_pit_stop, make_session

SESSION = make_session()
ENTRY = make_entry("entry_a", SESSION, grid=1, position=1)
LAP = make_lap(ENTRY, 7, 90_000)


def only(fault: str, seed: int = 0) -> ChaosSettings:
    return ChaosSettings.model_validate({"seed": seed, f"{fault}_rate": 1.0})


def ghosts(row: Any, chaos: ChaosSettings) -> list[Any]:
    return [ghost for _, ghost in ghost_rows(row, chaos)]


def test_every_rate_defaults_to_zero_and_nothing_is_injected() -> None:
    chaos = ReplayerSettings().chaos

    assert ghosts(LAP, chaos) == []
    assert ghosts(ENTRY, chaos) == []
    assert drift_target(chaos, "session", 0) is None


def test_a_non_positive_lap_time_is_an_extra_row_and_leaves_the_real_one_alone() -> None:
    [(fault, ghost)] = ghost_rows(LAP, only("non_positive_lap_time"))

    assert fault is Fault.NON_POSITIVE_LAP_TIME
    assert isinstance(ghost, LapRow)
    assert ghost.lap_time_ms is not None
    assert ghost.lap_time_ms <= 0
    assert ghost.id != LAP.id
    assert ghost.source_ref == f"chaos:non_positive_lap_time:{LAP.source_ref}"
    assert LAP.lap_time_ms == 90_000


def test_a_null_reference_drops_either_the_driver_or_the_session() -> None:
    nulled = set()
    for number in range(40):
        entry = make_entry(f"entry_{number}", SESSION, grid=1, position=1)
        [ghost] = ghosts(entry, only("null_reference"))
        assert isinstance(ghost, SessionEntryRow)
        values: tuple[object, object] = (ghost.driver_id, ghost.session_id)
        assert values.count(None) == 1
        nulled.add("driver_id" if ghost.driver_id is None else "session_id")

    assert nulled == {"driver_id", "session_id"}


def test_an_unknown_status_is_not_in_the_vocabulary() -> None:
    [ghost] = ghosts(ENTRY, only("unknown_status"))

    assert isinstance(ghost, SessionEntryRow)
    assert str(ghost.status) == UNKNOWN_STATUS


def test_a_bad_lap_number_repeats_the_current_lap_or_an_earlier_one() -> None:
    numbers = set()
    for seed in range(60):
        [ghost] = ghosts(LAP, only("lap_number", seed))
        assert isinstance(ghost, LapRow)
        assert ghost.session_entry_id == LAP.session_entry_id
        assert 1 <= ghost.lap_number <= LAP.lap_number
        assert ghost.lap_time_ms == LAP.lap_time_ms
        numbers.add(ghost.lap_number)

    assert LAP.lap_number in numbers
    assert any(number < LAP.lap_number for number in numbers)


def test_the_first_lap_can_only_be_duplicated() -> None:
    first = make_lap(ENTRY, 1, 90_000)

    for seed in range(20):
        [ghost] = ghosts(first, only("lap_number", seed))
        assert isinstance(ghost, LapRow)
        assert ghost.lap_number == 1


def test_rows_of_other_tables_are_never_touched() -> None:
    everything = ChaosSettings(
        non_positive_lap_time_rate=1,
        null_reference_rate=1,
        unknown_status_rate=1,
        lap_number_rate=1,
    )

    assert ghosts(make_pit_stop(ENTRY, 1, 7), everything) == []
    assert ghosts(SESSION, everything) == []


def test_the_same_seed_makes_the_same_choices_and_another_seed_does_not() -> None:
    laps = [make_lap(ENTRY, n, 90_000) for n in range(1, 200)]

    def chosen(seed: int) -> list[str]:
        chaos = ChaosSettings(seed=seed, non_positive_lap_time_rate=0.2)
        return [g.source_ref for lap in laps for g in ghosts(lap, chaos)]

    assert chosen(1) == chosen(1)
    assert chosen(1) != chosen(2)
    assert 15 < len(chosen(1)) < 70


def test_drift_lasts_for_the_configured_number_of_events() -> None:
    chaos = ChaosSettings.model_validate(
        {"seed": 3, "schema_drift": {"rate": 0.02, "table": "laps", "duration_events": 10}}
    )
    active = [drift_target(chaos, "race", i) is Table.LAPS for i in range(600)]
    runs: list[int] = []
    for previous, current in zip([False, *active], active, strict=False):
        if current and not previous:
            runs.append(1)
        elif current:
            runs[-1] += 1

    assert runs
    assert all(length >= 10 for length in runs[:-1])
    assert not all(active)


def test_a_drift_rate_of_one_keeps_the_column_there() -> None:
    chaos = ChaosSettings.model_validate({"schema_drift": {"rate": 1, "table": "pit_stops"}})

    assert all(drift_target(chaos, "race", i) is Table.PIT_STOPS for i in range(50))


@pytest.mark.parametrize(
    "values",
    [
        {"non_positive_lap_time_rate": -0.1},
        {"null_reference_rate": 1.5},
        {"unknown": 1},
        {"schema_drift": {"table": "nope"}},
        {"schema_drift": {"duration_events": 0}},
    ],
)
def test_invalid_chaos_settings_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ChaosSettings.model_validate(values)
