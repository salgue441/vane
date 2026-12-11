"""What the agent gives back for a question."""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from vane_agent.domain.results import QueryResult
from vane_models.domain.chat import ChatResult


class Route(StrEnum):
    """Which way a question went."""

    ANSWER = "answer"
    CLARIFY = "clarify"
    REFUSE_INJECTION = "refuse_injection"
    REFUSE_UNANSWERABLE = "refuse_unanswerable"


class Caveat(StrEnum):
    """Something the reader of an answer should know before trusting it."""

    STALE_DATA = "stale_data"
    LAST_RUN_FAILED = "last_run_failed"
    DLQ_ANOMALY = "dlq_anomaly"
    RESULT_TRUNCATED = "result_truncated"
    EMPTY_RESULT = "empty_result"
    ALL_NULL_AGGREGATE = "all_null_aggregate"
    NO_SNAPSHOT_HEALTH = "no_snapshot_health"


@dataclass(frozen=True, slots=True)
class ClarificationOption:
    """One reading the user can pick."""

    label: str
    meaning: str


@dataclass(frozen=True, slots=True)
class Clarification:
    """A question back to the user.

    Attributes:
        question: What to ask.
        options: The answers accepted.

    """

    question: str
    options: tuple[ClarificationOption, ...]


@dataclass(frozen=True, slots=True)
class UsageTotals:
    """What the language model calls of one question used.

    Attributes:
        calls: Calls made.
        input_tokens: Prompt tokens.
        output_tokens: Reply tokens.
        latency_ms: Time spent in the model.
        priced_cost: Cost of the calls that have a price.
        unpriced_calls: Calls whose cost is unknown: the model has no
            configured price, or the call reported no usage.

    """

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    priced_cost: Decimal = Decimal(0)
    unpriced_calls: int = 0

    @property
    def cost(self) -> Decimal | None:
        """Cost of every call, or None when any of them is unknown."""
        return None if self.unpriced_calls else self.priced_cost

    def add(self, reply: ChatResult, cost: Decimal | None) -> "UsageTotals":
        """Return the totals including one completed call and its cost, if known."""
        return UsageTotals(
            self.calls + 1,
            self.input_tokens + reply.usage.input_tokens,
            self.output_tokens + reply.usage.output_tokens,
            self.latency_ms + reply.latency_ms,
            self.priced_cost + (cost or Decimal(0)),
            self.unpriced_calls + (cost is None),
        )

    def add_failed_call(self) -> "UsageTotals":
        """Return the totals including a call whose reply was unusable."""
        return replace(self, calls=self.calls + 1, unpriced_calls=self.unpriced_calls + 1)


@dataclass(frozen=True, slots=True)
class Answer:
    """The outcome of one question.

    Attributes:
        route: Which way the question went.
        text: What to show the user.
        sql: The query that produced ``result``, as executed.
        result: The rows; ``None`` when nothing was run successfully.
        caveats: Reasons to read the answer with care.
        attempts: How many queries the model proposed.
        snapshot_run_id: The data the answer was read from.
        clarification: Set when ``route`` is ``CLARIFY``.
        usage: Language model usage.

    """

    route: Route
    text: str
    sql: str | None = None
    result: QueryResult | None = None
    caveats: tuple[Caveat, ...] = ()
    attempts: int = 0
    snapshot_run_id: str | None = None
    clarification: Clarification | None = None
    usage: UsageTotals = UsageTotals()
