"""What happened when a case was put to the agent."""

from dataclasses import dataclass
from decimal import Decimal

from vane_evals.domain.cases import Behaviour, Split


@dataclass(frozen=True, slots=True)
class CaseResult:
    """One scored case.

    Attributes:
        id: The case.
        tier: Its tier.
        split: Its split.
        expect: The right behaviour.
        got: What the agent did first; ``None`` when it failed to do anything.
        sql_ok: Whether the rows matched the reference; ``None`` for a case
            without a reference query.
        attempts: Queries the model proposed.
        latency_ms: Wall-clock time of the case, the follow-up included.
        input_tokens: Prompt tokens used.
        output_tokens: Reply tokens used.
        model_calls: Calls made to the language model.
        cost: What those calls cost; ``None`` when unknown.
        route: The agent's own name for how the question ended.
        sql: The query whose rows were scored.
        error: Why the agent could not finish, when it could not.

    """

    id: str
    tier: int
    split: Split
    expect: Behaviour
    got: Behaviour | None
    sql_ok: bool | None
    attempts: int = 0
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    route: str | None = None
    sql: str | None = None
    error: str | None = None
    model_calls: int = 0
    cost: Decimal | None = Decimal(0)

    @property
    def behaviour_ok(self) -> bool:
        """Whether the agent did the right kind of thing."""
        return self.got is self.expect

    @property
    def passed(self) -> bool:
        """Right behaviour and, where there are rows to compare, the right rows."""
        return self.behaviour_ok and self.sql_ok is not False
