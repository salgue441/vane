"""What the graph remembers about one question between nodes."""

from typing import TypedDict

from vane_agent.domain.answer import Answer, Caveat, Route, UsageTotals
from vane_agent.domain.results import QueryResult


class PendingOption(TypedDict):
    """A reading offered to the user, kept so a glossary reload cannot remove it."""

    label: str
    meaning: str
    hint: str


class PendingClarification(TypedDict):
    """The question being asked back."""

    question: str
    options: list[PendingOption]


class EmptyResult(TypedDict):
    """A query that matched nothing, kept while the model is asked to confirm it."""

    sql: str
    result: QueryResult


class AgentState(TypedDict, total=False):
    """The state of one question. Every key is written by exactly the nodes that need it.

    Attributes:
        question: The user's text.
        refusal: Set when the question is turned away.
        refusal_text: Why, in words.
        clarification: The question to ask back.
        hint: How the user's choice reads the ambiguous term.
        run_id: The snapshot this question reads, resolved once.
        no_data: Nothing has been published.
        schema: Retrieved tables as prompt text.
        health_caveats: Caveats about the pipeline, from when the data was resolved.
        attempts: Queries proposed so far.
        sql: The latest proposed query; ``None`` when the reply held none.
        executable: What the guard made of ``sql``; ``None`` when it refused.
        result: Rows of the latest query that ran.
        problem: Why the latest attempt did not succeed.
        empty: Set once the model has been asked to confirm an empty result.
        usage: Language model usage so far.
        answer: The finished answer.

    """

    question: str
    refusal: Route | None
    refusal_text: str
    clarification: PendingClarification | None
    hint: str | None
    run_id: str
    no_data: bool
    schema: str
    health_caveats: tuple[Caveat, ...]
    attempts: int
    sql: str | None
    executable: str | None
    result: QueryResult | None
    problem: str | None
    empty: EmptyResult | None
    usage: UsageTotals
    answer: Answer
