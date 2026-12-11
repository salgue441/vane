"""Port for running dbt."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DbtOutcome:
    """The result of one dbt invocation.

    Attributes:
        success: Whether dbt finished without a failed model or test.
        error: A readable reason when it did not; ``None`` on success.

    """

    success: bool
    error: str | None = None


class DbtInvoker(Protocol):
    """Runs a dbt command line to completion."""

    def invoke(self, args: list[str]) -> DbtOutcome:
        """Run dbt with ``args``.

        Failures of the dbt run itself are returned, not raised. Any
        database connection dbt opened must be closed when this returns.
        """
        ...
