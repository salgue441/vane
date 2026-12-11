from datetime import date
from decimal import Decimal

from vane_agent.domain.answer import Caveat, UsageTotals
from vane_agent.domain.results import QueryResult
from vane_agent.domain.synthesis import answer_text, failure_text
from vane_models.domain.chat import ChatResult, FinishReason, Usage


def result(*rows: tuple[object, ...]) -> QueryResult:
    return QueryResult(("driver", "points"), ("VARCHAR", "DECIMAL"), rows, False, 1.0)


def test_rows_are_shown_as_a_table() -> None:
    text = answer_text(result(("Verstappen", Decimal("75.00")), ("Pi|pe\nline", None)), ())

    assert text.splitlines() == [
        "2 rows.",
        "",
        "| driver | points |",
        "|---|---|",
        "| Verstappen | 75.00 |",
        "| Pi\\|pe line |  |",
    ]


def test_one_row_is_singular_and_dates_are_readable() -> None:
    text = answer_text(result((date(2024, 3, 2), 1)), ())

    assert text.startswith("1 row.")
    assert "2024-03-02" in text


def test_a_long_result_is_shortened_in_the_text() -> None:
    text = answer_text(result(*[("x" * 500, n) for n in range(50)]), ())

    assert text.startswith("50 rows; the first 20 are shown.")
    assert max(map(len, text.splitlines())) < 200


def test_no_rows_says_so() -> None:
    assert answer_text(result(), (Caveat.EMPTY_RESULT,)).startswith("No matching rows.")


def test_caveats_are_spelled_out() -> None:
    text = answer_text(result(("a", 1)), tuple(Caveat))

    for fragment in ["out of date", "last pipeline run failed", "rejected", "cut off", "unknown"]:
        assert fragment in text


def test_a_failure_is_admitted() -> None:
    text = failure_text(3, "Binder Error: no such column")

    assert "3 attempts" in text
    assert "no such column" in text


def test_usage_adds_up() -> None:
    reply = ChatResult("x", Usage(10, 2), "m", "p", 5.0, FinishReason.STOP)

    totals = UsageTotals().add(reply, Decimal("0.5")).add(reply, Decimal("0.25")).add_failed_call()

    assert totals == UsageTotals(
        calls=3,
        input_tokens=20,
        output_tokens=4,
        latency_ms=10.0,
        priced_cost=Decimal("0.75"),
        unpriced_calls=1,
    )


def test_the_cost_is_the_sum_when_every_call_has_a_price() -> None:
    reply = ChatResult("{}", Usage(10, 2), "m", "p", 5.0, FinishReason.STOP)

    totals = UsageTotals().add(reply, Decimal("0.5")).add(reply, Decimal("0.25"))

    assert totals.cost == Decimal("0.75")


def test_the_cost_is_unknown_once_a_call_has_no_price() -> None:
    reply = ChatResult("{}", Usage(10, 2), "m", "p", 5.0, FinishReason.STOP)

    assert UsageTotals().add(reply, Decimal("0.5")).add(reply, None).cost is None
    assert UsageTotals().add_failed_call().cost is None


def test_no_calls_cost_nothing() -> None:
    assert UsageTotals().cost == Decimal(0)
