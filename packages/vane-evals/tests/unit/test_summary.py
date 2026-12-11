from dataclasses import replace
from decimal import Decimal

import pytest

from vane_evals.domain.cases import Behaviour, Split
from vane_evals.domain.outcomes import CaseResult
from vane_evals.domain.summary import summarise, summarise_by_split, total_usage


def result(  # noqa: PLR0913 - one keyword per field a test varies
    name: str,
    *,
    tier: int = 1,
    split: Split = Split.DEV,
    ok: bool = True,
    attempts: int = 1,
    latency_ms: float = 1000.0,
    expect: Behaviour = Behaviour.ANSWER,
    sql_ok: bool | None = None,
) -> CaseResult:
    return CaseResult(
        name,
        tier,
        split,
        expect,
        expect if ok else Behaviour.REFUSE if expect is Behaviour.ANSWER else Behaviour.ANSWER,
        sql_ok if sql_ok is not None else (ok if expect is Behaviour.ANSWER else None),
        attempts=attempts,
        latency_ms=latency_ms,
        input_tokens=attempts * 100,
        output_tokens=attempts * 10,
    )


def test_counts_passes_behaviour_and_rows_separately() -> None:
    summary = summarise(
        [
            result("a"),
            result("b", sql_ok=False),
            result("c", ok=False, attempts=0),
            result("d", expect=Behaviour.REFUSE, attempts=0),
        ]
    )

    assert (summary.cases, summary.passed, summary.behaviour_ok) == (4, 2, 3)
    assert (summary.sql_cases, summary.sql_ok) == (3, 1)
    assert summary.accuracy == pytest.approx(0.5)


def test_attempts_and_tokens_are_averaged_over_cases_that_used_the_model() -> None:
    summary = summarise([result("a", attempts=1), result("b", attempts=3), result("c", attempts=0)])

    assert summary.mean_attempts == pytest.approx(2.0)
    assert summary.mean_input_tokens == pytest.approx(200)
    assert summary.mean_output_tokens == pytest.approx(20)


def test_recovery_is_the_share_of_repaired_questions_that_end_right() -> None:
    summary = summarise(
        [result("a", attempts=2), result("b", attempts=3, sql_ok=False), result("c")]
    )

    assert (summary.repaired, summary.recovered) == (2, 1)


def test_latency_is_reported_at_the_median_and_95th_percentile() -> None:
    results = [result(str(n), latency_ms=n * 100.0) for n in range(1, 21)]

    summary = summarise(results)

    assert summary.p50_latency_ms == 1000.0
    assert summary.p95_latency_ms == 1900.0


def test_nothing_to_summarise() -> None:
    summary = summarise([])

    assert (summary.cases, summary.accuracy, summary.mean_attempts) == (0, 0.0, 0.0)
    assert summary.p95_latency_ms == 0.0


def test_groups_by_split_then_tier_with_totals() -> None:
    results = [
        result("a", tier=1),
        result("b", tier=2),
        result("c", tier=1, split=Split.HOLDOUT),
    ]

    groups = summarise_by_split(results)

    assert [(g.split, g.tier, g.summary.cases) for g in groups] == [
        ("dev", 1, 1),
        ("dev", 2, 1),
        ("dev", None, 2),
        ("holdout", 1, 1),
        ("holdout", None, 1),
        ("all", 1, 2),
        ("all", 2, 1),
        ("all", None, 3),
    ]


def used(calls: int, cost: Decimal | None, error: str | None = None) -> CaseResult:
    return replace(result("u", attempts=calls), model_calls=calls, cost=cost, error=error)


def test_model_usage_totals_calls_tokens_and_cost() -> None:
    usage = total_usage([used(1, Decimal("0.5")), used(2, Decimal("0.25"))])

    assert (usage.calls, usage.input_tokens, usage.output_tokens) == (3, 300, 30)
    assert usage.cost == Decimal("0.75")
    assert usage.uncounted_cases == 0


def test_one_unknown_cost_makes_the_total_unknown() -> None:
    assert total_usage([used(1, Decimal("0.5")), used(1, None)]).cost is None


def test_cases_that_broke_off_are_counted_as_missing_from_the_usage() -> None:
    assert total_usage([used(0, Decimal(0), error="ModelTimeoutError: x")]).uncounted_cases == 1
