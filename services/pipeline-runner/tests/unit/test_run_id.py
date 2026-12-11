from datetime import UTC, datetime, timedelta, timezone

import pytest

from vane_runner.domain.run_id import format_run_id, run_id_time
from vane_snapshots import RUN_ID_PATTERN


def test_run_id_is_a_utc_timestamp_and_a_hex_token() -> None:
    moment = datetime(2026, 12, 10, 23, 15, 1, 999_999, tzinfo=UTC)

    assert format_run_id(moment, "a1b2c3") == "20261210T231501999999Z-a1b2c3"


def test_run_id_converts_other_zones_to_utc() -> None:
    moment = datetime(2026, 12, 11, 1, 15, 1, tzinfo=timezone(timedelta(hours=2)))

    assert format_run_id(moment, "000000") == "20261210T231501000000Z-000000"


def test_naive_times_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone"):
        format_run_id(datetime(2026, 12, 10, 23, 15, 1), "000000")


def test_run_ids_sort_chronologically() -> None:
    earlier = format_run_id(datetime(2026, 12, 9, 23, 59, 59, tzinfo=UTC), "ffffff")
    later = format_run_id(datetime(2026, 12, 10, 0, 0, 0, tzinfo=UTC), "000000")

    assert sorted([later, earlier]) == [earlier, later]


def test_ids_from_within_one_second_sort_by_time_whatever_the_token() -> None:
    earlier = format_run_id(datetime(2026, 12, 10, 10, 0, 0, 1, tzinfo=UTC), "ffffff")
    later = format_run_id(datetime(2026, 12, 10, 10, 0, 0, 2, tzinfo=UTC), "000000")

    assert earlier < later


def test_pattern_accepts_only_well_formed_ids() -> None:
    assert RUN_ID_PATTERN.fullmatch("20261210T231501999999Z-a1b2c3")
    for bad in [
        "",
        "../x",
        "20261210T231501Z-a1b2c3",
        "20261210T231501999999Z-A1B2C3",
        "20261210T231501999999Z-a1b2c",
        "x20261210T231501999999Z-a1b2c3",
    ]:
        assert RUN_ID_PATTERN.fullmatch(bad) is None


def test_the_time_can_be_read_back() -> None:
    moment = datetime(2026, 12, 10, 23, 15, 1, 42, tzinfo=UTC)

    assert run_id_time(format_run_id(moment, "a1b2c3")) == moment
