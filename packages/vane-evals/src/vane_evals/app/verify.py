"""Check that the golden dataset still holds on a snapshot."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

from vane_evals.domain.cases import Case
from vane_evals.domain.fingerprint import fingerprint
from vane_evals.ports.reference import Reference

type Guard = Callable[[str], str | None]
"""Says why the agent would refuse to run a query, or ``None`` when it would."""


@dataclass(slots=True)
class Verification:
    """What checking the reference queries found.

    Attributes:
        problems: One line per thing that is wrong.
        fingerprints: Digest of each reference result, by case id.

    """

    problems: list[str] = field(default_factory=list)
    fingerprints: dict[str, str] = field(default_factory=dict)


def verify_cases(  # noqa: PLR0913 - each is a separate, named condition
    cases: Iterable[Case],
    reference: Reference,
    *,
    guard: Guard,
    max_rows: int,
    require_rows: bool = True,
    expected: Mapping[str, str] | None = None,
) -> Verification:
    """Run every reference query and check it could be answered.

    Args:
        cases: The golden cases.
        reference: Runs the queries.
        guard: The agent's own check; a query it rejects can never be matched.
        max_rows: Most rows the agent returns.
        require_rows: Whether an empty reference result is a mistake.
        expected: Recorded fingerprints the results must equal.

    Returns:
        The problems found and the fingerprints.

    """
    report = Verification()
    for case in cases:
        if case.sql is None:
            continue
        try:
            rows = reference.rows(case.sql)
        except Exception as error:
            report.problems.append(f"{case.id}: the reference query fails: {error}")
            continue
        digest = fingerprint(rows, ordered=case.ordered)
        report.fingerprints[case.id] = digest
        found = [
            f"the agent's guard rejects the reference query: {refusal}"
            if (refusal := guard(case.sql))
            else None,
            _wrong_size(len(rows), max_rows, require_rows),
            None if expected is None else _differs(expected.get(case.id), digest),
        ]
        report.problems += [f"{case.id}: {problem}" for problem in found if problem]
    return report


def _wrong_size(rows: int, max_rows: int, require_rows: bool) -> str | None:
    if require_rows and not rows:
        return "the reference query returns no rows"
    if rows > max_rows:
        return (
            f"the reference query returns {rows} rows, more than the agent may return ({max_rows})"
        )
    return None


def _differs(recorded: str | None, digest: str) -> str | None:
    if recorded is None:
        return "no result is recorded for this case"
    return None if recorded == digest else "the result differs from the recorded one"
