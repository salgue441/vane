"""Totals over scored cases."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from vane_evals.domain.cases import Split
from vane_evals.domain.outcomes import CaseResult

ALL = "all"


@dataclass(frozen=True, slots=True)
class Summary:
    """Scores of a group of cases.

    Attributes:
        cases: Cases in the group.
        passed: Right behaviour and, where scored, right rows.
        behaviour_ok: Right behaviour.
        sql_cases: Cases with a reference query.
        sql_ok: Of those, the ones whose rows matched.
        mean_attempts: Queries proposed, over cases where the model was asked.
        repaired: Cases that needed more than one query.
        recovered: Of those, the ones that passed.
        p50_latency_ms: Median time per case.
        p95_latency_ms: 95th percentile time per case.
        mean_input_tokens: Prompt tokens, over cases where the model was asked.
        mean_output_tokens: Reply tokens, likewise.

    """

    cases: int
    passed: int
    behaviour_ok: int
    sql_cases: int
    sql_ok: int
    mean_attempts: float
    repaired: int
    recovered: int
    p50_latency_ms: float
    p95_latency_ms: float
    mean_input_tokens: float
    mean_output_tokens: float

    @property
    def accuracy(self) -> float:
        """Share of cases passed."""
        return self.passed / self.cases if self.cases else 0.0


@dataclass(frozen=True, slots=True)
class Group:
    """The summary of one split and tier; ``tier`` is ``None`` for all tiers."""

    split: str
    tier: int | None
    summary: Summary


def summarise(results: Sequence[CaseResult]) -> Summary:
    """Total up ``results``."""
    asked = [r for r in results if r.attempts]
    repaired = [r for r in results if r.attempts > 1]
    latencies = sorted(r.latency_ms for r in results)
    return Summary(
        cases=len(results),
        passed=sum(r.passed for r in results),
        behaviour_ok=sum(r.behaviour_ok for r in results),
        sql_cases=sum(r.sql_ok is not None for r in results),
        sql_ok=sum(r.sql_ok is True for r in results),
        mean_attempts=_mean([r.attempts for r in asked]),
        repaired=len(repaired),
        recovered=sum(r.passed for r in repaired),
        p50_latency_ms=_percentile(latencies, 0.50),
        p95_latency_ms=_percentile(latencies, 0.95),
        mean_input_tokens=_mean([r.input_tokens for r in asked]),
        mean_output_tokens=_mean([r.output_tokens for r in asked]),
    )


@dataclass(frozen=True, slots=True)
class ModelUsage:
    """What a run asked of the language model.

    Attributes:
        calls: Calls made.
        input_tokens: Prompt tokens.
        output_tokens: Reply tokens.
        cost: Total cost; ``None`` when any of it is unknown.
        uncounted_cases: Cases that broke off, whose usage was lost.

    """

    calls: int
    input_tokens: int
    output_tokens: int
    cost: Decimal | None
    uncounted_cases: int


def total_usage(results: Sequence[CaseResult]) -> ModelUsage:
    """Total up the model usage of ``results``."""
    costs = [r.cost for r in results]
    known = [cost for cost in costs if cost is not None]
    return ModelUsage(
        calls=sum(r.model_calls for r in results),
        input_tokens=sum(r.input_tokens for r in results),
        output_tokens=sum(r.output_tokens for r in results),
        cost=sum(known, Decimal(0)) if len(known) == len(costs) else None,
        uncounted_cases=sum(r.error is not None for r in results),
    )


def summarise_by_split(results: Sequence[CaseResult]) -> list[Group]:
    """Summaries per split and tier, each split followed by its total."""
    groups = []
    for split in (Split.DEV.value, Split.HOLDOUT.value, ALL):
        members = [r for r in results if split in (ALL, r.split.value)]
        if not members:
            continue
        for tier in sorted({r.tier for r in members}):
            groups.append(Group(split, tier, summarise([r for r in members if r.tier == tier])))
        groups.append(Group(split, None, summarise(members)))
    return groups


def _mean(values: Sequence[int]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentile(ordered: Sequence[float], share: float) -> float:
    """Nearest-rank percentile of already sorted values."""
    if not ordered:
        return 0.0
    return ordered[max(math.ceil(share * len(ordered)) - 1, 0)]
