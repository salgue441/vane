from vane_consumer.domain.envelope import Op
from vane_consumer.domain.rules import DomainReason, LapNumberRule


def lap(lap_id: str, number: int, entry: str = "entry") -> dict[str, object]:
    return {"id": lap_id, "session_entry_id": entry, "lap_number": number}


def reason(rule: LapNumberRule, record: dict[str, object], op: Op = Op.CREATE) -> str | None:
    violation = rule.check("laps", op, record)
    return violation.reason if violation else None


def test_each_lap_number_of_an_entry_belongs_to_one_lap() -> None:
    rule = LapNumberRule()

    assert reason(rule, lap("a", 1)) is None
    assert reason(rule, lap("b", 2)) is None
    assert reason(rule, lap("c", 2)) is DomainReason.DUPLICATE_LAP_NUMBER


def test_a_late_row_claiming_an_earlier_lap_is_out_of_order() -> None:
    rule = LapNumberRule()
    for number in range(1, 4):
        rule.check("laps", Op.CREATE, lap(f"lap-{number}", number))

    assert reason(rule, lap("late", 1)) is DomainReason.OUT_OF_ORDER_LAP_NUMBER


def test_laps_may_arrive_in_any_order_as_long_as_numbers_do_not_repeat() -> None:
    rule = LapNumberRule()

    assert [reason(rule, lap(f"lap-{n}", n)) for n in (3, 1, 2)] == [None, None, None]


def test_the_same_lap_may_be_delivered_or_updated_again() -> None:
    rule = LapNumberRule()
    rule.check("laps", Op.CREATE, lap("a", 1))

    assert reason(rule, lap("a", 1)) is None
    assert reason(rule, lap("a", 1), Op.UPDATE) is None


def test_a_renumbered_lap_frees_its_old_number() -> None:
    rule = LapNumberRule()
    rule.check("laps", Op.CREATE, lap("a", 1))
    rule.check("laps", Op.UPDATE, lap("a", 2))

    assert reason(rule, lap("b", 1)) is None
    assert reason(rule, lap("c", 2)) is not None


def test_a_deleted_lap_frees_its_number() -> None:
    rule = LapNumberRule()
    rule.check("laps", Op.CREATE, lap("a", 1))

    assert reason(rule, lap("a", 1), Op.DELETE) is None
    assert reason(rule, lap("b", 1)) is None


def test_entries_are_independent_and_other_streams_are_ignored() -> None:
    rule = LapNumberRule()
    rule.check("laps", Op.CREATE, lap("a", 1))

    assert reason(rule, lap("b", 1, entry="other")) is None
    assert rule.check("pit_stops", Op.CREATE, lap("c", 1)) is None


def test_the_rule_remembers_only_the_most_recent_entries() -> None:
    rule = LapNumberRule(max_entries=2)
    for entry in ("first", "second", "third"):
        rule.check("laps", Op.CREATE, lap(f"{entry}-lap", 1, entry))

    assert reason(rule, lap("x", 1, entry="third")) is not None
    assert reason(rule, lap("y", 1, entry="first")) is None
