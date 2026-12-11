"""A run as JSON for programs and as Markdown for people."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict

from vane_evals.domain.cases import Split
from vane_evals.domain.outcomes import CaseResult
from vane_evals.domain.summary import Group, summarise_by_split

_HEADER = (
    "| Split | Tier | Cases | Passed | Behaviour | Rows right | Attempts | p50 s | p95 s |\n"
    "|---|---|---|---|---|---|---|---|---|"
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
        "cases": [
            asdict(result) | {"behaviour_ok": result.behaviour_ok, "passed": result.passed}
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
    failed = [r for r in results if r.split is Split.DEV and not r.passed]
    lines += ["", "## Failed development cases", ""]
    lines += ["| Case | Expected | Did | Rows right | Error |", "|---|---|---|---|---|"]
    lines += [_failure(result) for result in failed]
    return "\n".join(lines) + "\n"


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
