"""A run as JSON for programs and as Markdown for people."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from decimal import Decimal

from vane_evals.domain.cases import Split
from vane_evals.domain.outcomes import CaseResult
from vane_evals.domain.summary import Group, ModelUsage, summarise_by_split, total_usage

_HEADER = (
    "| Split | Tier | Cases | Passed | Behaviour | Rows right | Attempts | p50 s | p95 s |\n"
    "|---|---|---|---|---|---|---|---|---|"
)
_USAGE_HEADER = "| Model | Calls | Input tokens | Output tokens | Cost |\n|---|---|---|---|---|"
_USAGE_NOTE = (
    "Chat model calls only; embeddings are not counted. Cost comes from the prices in "
    "the settings and is unknown without one. A local model has no per-token fee, but "
    "its hardware and electricity are not measured."
)


def to_document(results: Sequence[CaseResult], meta: Mapping[str, object]) -> dict[str, object]:
    """Everything about a run, ready for ``json.dump``."""
    return {
        "meta": dict(meta),
        "summaries": [
            {
                "split": group.split,
                "tier": group.tier,
                **asdict(group.summary),
                "accuracy": group.summary.accuracy,
            }
            for group in summarise_by_split(results)
        ],
        # One run measures one chat model; a list leaves room for more.
        "usage": [_usage_entry(meta, total_usage(results))],
        "cases": [
            asdict(result)
            | {
                "cost": _decimal(result.cost),
                "behaviour_ok": result.behaviour_ok,
                "passed": result.passed,
            }
            for result in results
        ],
    }


def to_markdown(results: Sequence[CaseResult], meta: Mapping[str, object]) -> str:
    """Render the run as tables.

    Failures are listed for the development split only, so that reading a
    report does not show which held-out cases fail.
    """
    lines = ["# Evaluation run", "", "| | |", "|---|---|"]
    lines += [f"| {key} | {value} |" for key, value in meta.items()]
    lines += ["", "## Scores", "", _HEADER]
    lines += [_row(group) for group in summarise_by_split(results)]
    lines += _usage_section(meta, total_usage(results))
    failed = [r for r in results if r.split is Split.DEV and not r.passed]
    lines += ["", "## Failed development cases", ""]
    lines += ["| Case | Expected | Did | Rows right | Error |", "|---|---|---|---|---|"]
    lines += [_failure(result) for result in failed]
    return "\n".join(lines) + "\n"


def _usage_entry(meta: Mapping[str, object], usage: ModelUsage) -> dict[str, object]:
    return {"model": meta.get("model"), **asdict(usage), "cost": _decimal(usage.cost)}


def _decimal(value: Decimal | None) -> str | None:
    """Spell a cost for JSON without losing digits."""
    return None if value is None else format(value, "f")


def _usage_section(meta: Mapping[str, object], usage: ModelUsage) -> list[str]:
    cost = _decimal(usage.cost) or "unknown (no price configured)"
    cells = (meta.get("model"), usage.calls, usage.input_tokens, usage.output_tokens, cost)
    lines = ["", "## Model usage", "", _USAGE_HEADER]
    lines += ["| " + " | ".join(str(cell) for cell in cells) + " |", "", _USAGE_NOTE]
    if usage.uncounted_cases:
        cases = "case" if usage.uncounted_cases == 1 else "cases"
        lines += ["", f"Not counted: {usage.uncounted_cases} {cases} that broke off."]
    return lines


def _row(group: Group) -> str:
    s = group.summary
    cells = (
        group.split,
        "all" if group.tier is None else group.tier,
        s.cases,
        f"{s.passed}/{s.cases} ({s.accuracy:.0%})",
        f"{s.behaviour_ok}/{s.cases}",
        f"{s.sql_ok}/{s.sql_cases}" if s.sql_cases else "-",
        f"{s.mean_attempts:.2f}",
        f"{s.p50_latency_ms / 1000:.1f}",
        f"{s.p95_latency_ms / 1000:.1f}",
    )
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _failure(result: CaseResult) -> str:
    did = "error" if result.got is None else result.got.value
    rows = {True: "yes", False: "no", None: "-"}[result.sql_ok]
    error = (result.error or "").replace("|", "\\|").replace("\n", " ")
    return f"| {result.id} | {result.expect.value} | {did} | {rows} | {error} |"
