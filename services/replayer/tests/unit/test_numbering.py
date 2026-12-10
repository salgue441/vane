from vane_replayer.domain.numbering import LapNumbering
from vane_replayer.domain.source import SourceLap


def lap(lap_id: str, entry: str, number: str) -> SourceLap:
    return SourceLap(
        id=lap_id,
        api_id=f"lap_{lap_id}",
        session_entry_id=entry,
        number=number,
        position="",
        time="00:01:30.000",
        is_deleted="f",
    )


def test_numbered_laps_keep_their_number() -> None:
    laps = [lap("1", "e", "1"), lap("2", "e", "3")]

    numbering = LapNumbering.from_laps(laps)

    assert [numbering.number_for(item) for item in laps] == [1, 3]


def test_unnumbered_lap_follows_the_entry_highest_number() -> None:
    laps = [lap("1", "e", "4"), lap("2", "e", ""), lap("3", "e", "2")]

    numbering = LapNumbering.from_laps(laps)

    assert numbering.number_for(laps[1]) == 5


def test_entry_with_only_unnumbered_laps_counts_from_one() -> None:
    laps = [lap("1", "e", ""), lap("2", "e", "")]

    numbering = LapNumbering.from_laps(laps)

    assert [numbering.number_for(item) for item in laps] == [1, 2]


def test_numbering_is_independent_per_entry() -> None:
    laps = [lap("1", "a", "6"), lap("2", "a", ""), lap("3", "b", "")]

    numbering = LapNumbering.from_laps(laps)

    assert numbering.number_for(laps[1]) == 7
    assert numbering.number_for(laps[2]) == 1


def test_asking_twice_for_the_same_lap_gives_the_same_number() -> None:
    laps = [lap("1", "a", "6"), lap("2", "a", ""), lap("3", "a", "")]
    numbering = LapNumbering.from_laps(laps)

    first = [numbering.number_for(item) for item in laps]
    second = [numbering.number_for(item) for item in laps]

    assert first == second == [6, 7, 8]
