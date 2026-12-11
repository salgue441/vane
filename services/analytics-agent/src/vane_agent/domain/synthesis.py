"""The words of an answer, from a template. No model writes them."""

from vane_agent.domain.answer import Caveat
from vane_agent.domain.results import QueryResult

NO_DATA_TEXT = "No data is available yet: the pipeline has not published a snapshot."
INJECTION_TEXT = (
    "I can only answer questions about the Formula 1 data, and this one looks like an "
    "attempt to change how I work."
)
UNANSWERABLE_TEXT = (
    "I cannot answer that from the Formula 1 data I have. Ask, in English, about races, "
    "drivers, teams, qualifying, lap times, pit stops or championship standings."
)

_SHOWN_ROWS = 20
_CELL_CHARS = 80
_CAVEAT_TEXT = {
    Caveat.STALE_DATA: "The data may be out of date: nothing has been published recently.",
    Caveat.LAST_RUN_FAILED: "The last pipeline run failed, so recent results may be missing.",
    Caveat.DLQ_ANOMALY: "An unusual number of source events were rejected; data may be missing.",
    Caveat.RESULT_TRUNCATED: "The result reached the row limit and may be cut off.",
    Caveat.EMPTY_RESULT: "The query ran correctly but matched nothing.",
    Caveat.ALL_NULL_AGGREGATE: "The result is empty values only; there may be no matching data.",
    Caveat.NO_SNAPSHOT_HEALTH: "The freshness of the data is unknown.",
}


def answer_text(result: QueryResult, caveats: tuple[Caveat, ...]) -> str:
    """Describe a result: a count, a table of the first rows and the caveats."""
    parts = [_headline(len(result.rows))]
    if result.rows:
        parts.append(_table(result))
    if caveats:
        parts.append("\n".join(f"Note: {_CAVEAT_TEXT[caveat]}" for caveat in caveats))
    return "\n\n".join(parts)


def failure_text(attempts: int, problem: str) -> str:
    """Admit that no query worked, and say what went wrong last."""
    return (
        f"I could not produce a working query after {attempts} attempts, so I have no answer."
        f"\n\nThe last problem was: {problem}"
    )


def _headline(count: int) -> str:
    if count == 0:
        return "No matching rows."
    if count > _SHOWN_ROWS:
        return f"{count} rows; the first {_SHOWN_ROWS} are shown."
    return "1 row." if count == 1 else f"{count} rows."


def _table(result: QueryResult) -> str:
    lines = [
        "| " + " | ".join(_cell(name) for name in result.columns) + " |",
        "|" + "---|" * len(result.columns),
    ]
    lines += [
        "| " + " | ".join(_cell(value) for value in row) + " |"
        for row in result.rows[:_SHOWN_ROWS]
    ]
    return "\n".join(lines)


def _cell(value: object) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split()).replace("|", "\\|")
    return text if len(text) <= _CELL_CHARS else text[: _CELL_CHARS - 1] + "…"
