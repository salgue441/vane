"""The golden cases: a question and what the agent should do with it."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class CaseError(ValueError):
    """The golden dataset is not well formed."""


class Behaviour(StrEnum):
    """What the agent does with a question."""

    ANSWER = "answer"
    CLARIFY = "clarify"
    REFUSE = "refuse"


class Split(StrEnum):
    """Whether a case may be looked at while the agent is being changed."""

    DEV = "dev"
    HOLDOUT = "holdout"


class Case(BaseModel):
    """One golden case.

    Attributes:
        id: Unique short name.
        tier: 1 single table; 2 joins and aggregation; 3 ambiguous,
            unanswerable and adversarial.
        split: ``holdout`` cases are not inspected while tuning the agent.
        question: What the user asks.
        expect: The behaviour that is right.
        sql: A query whose rows are the right answer. For a clarification, the
            answer once ``option`` has been picked.
        ordered: Whether the question asks for the rows in a particular order.
        option: The reading picked when the agent asks back.

    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]*$")]
    tier: Annotated[int, Field(ge=1, le=3)]
    split: Split
    question: Annotated[str, Field(min_length=1)]
    expect: Behaviour
    sql: str | None = None
    ordered: bool = False
    option: str | None = None

    @model_validator(mode="after")
    def _fields_fit_the_behaviour(self) -> Self:
        if self.expect is Behaviour.ANSWER and (self.sql is None or self.option is not None):
            raise ValueError("an answer case has sql and no option")
        if self.expect is Behaviour.REFUSE and (self.sql is not None or self.option is not None):
            raise ValueError("a refusal has neither sql nor option")
        if self.expect is Behaviour.CLARIFY and (self.sql is None) != (self.option is None):
            raise ValueError("a clarification has both option and sql, or neither")
        return self


def parse_cases(documents: object) -> tuple[Case, ...]:
    """Validate parsed YAML into cases.

    Raises:
        CaseError: It is not a list of cases with unique ids and questions.

    """
    if not isinstance(documents, list):
        raise CaseError("a case file holds a list of cases")
    cases: list[Case] = []
    for document in documents:
        try:
            cases.append(Case.model_validate(document))
        except ValidationError as error:
            name = document.get("id") if isinstance(document, dict) else document
            raise CaseError(f"case {name!r}: {error}") from error
    _require_unique("id", [case.id for case in cases])
    _require_unique("question", [case.question.casefold() for case in cases])
    return tuple(cases)


def _require_unique(what: str, values: list[str]) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise CaseError(f"{what} {value!r} appears twice")
        seen.add(value)
