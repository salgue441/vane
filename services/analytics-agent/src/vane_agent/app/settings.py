"""Settings of the analytics agent, loaded from ``config/analytics-agent.yaml``.

Everything here is reloadable: each question pins the settings in force when it
arrives. The one exception is ``query.max_concurrent``, read at start-up.
"""

import re
from typing import Annotated, Self

from pydantic import Field, field_validator, model_validator

from vane_agent.domain.screening import DEFAULT_INJECTION_PATTERNS
from vane_config.domain.settings import Settings
from vane_models.app.settings import ModelSection, ModelsSettings

_Probability = Annotated[float, Field(ge=0, le=1)]


class ScreenSettings(Settings):
    """The input screen.

    Attributes:
        max_question_chars: Longest question accepted.
        injection_patterns: Regular expressions that refuse a question outright.
        injection_threshold: Classifier confidence from which a question is
            refused as an injection.

    """

    max_question_chars: Annotated[int, Field(gt=0, le=4000)] = 500
    injection_patterns: tuple[str, ...] = DEFAULT_INJECTION_PATTERNS
    injection_threshold: _Probability = 0.75

    @field_validator("injection_patterns")
    @classmethod
    def _patterns_compile(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"invalid pattern: {error}") from error
        return patterns


class ClassifiersSettings(Settings):
    """Which model screens for each thing; any ``vane_models`` classifier.

    ``sklearn`` with no ``model`` is trained from the labelled examples; with
    one, that file is loaded.

    Attributes:
        injection: Labels a question ``injection`` or ``benign``.
        answerability: Labels it ``answerable``, ``ambiguous`` or ``unanswerable``.

    """

    injection: ModelSection = ModelSection(provider="sklearn")
    answerability: ModelSection = ModelSection(provider="sklearn")

    def by_task(self) -> dict[str, ModelSection]:
        """Return the sections keyed by task name."""
        return {"injection": self.injection, "answerability": self.answerability}


class AmbiguitySettings(Settings):
    """The answerability check.

    Attributes:
        unanswerable_threshold: Classifier confidence from which a question is
            refused as unanswerable.
        out_of_scope_override: A question naming nothing from the glossary's
            ``scope_terms`` is still accepted when the classifier is at least
            this confident that it can be answered.

    """

    unanswerable_threshold: _Probability = 0.6
    out_of_scope_override: _Probability = 0.75


class RetrievalSettings(Settings):
    """Schema retrieval: how many tables a prompt gets, before joined ones."""

    top_k: Annotated[int, Field(gt=0, le=20)] = 4


class GenerationSettings(Settings):
    """How the model is asked for SQL.

    Attributes:
        max_attempts: Most queries proposed for one question, repairs included.
        temperature: Sampling temperature.
        max_tokens: Cap on one reply.

    """

    max_attempts: Annotated[int, Field(ge=1, le=5)] = 3
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.0
    max_tokens: Annotated[int, Field(gt=0)] = 1000


class QuerySettings(Settings):
    """Limits on the SQL that runs.

    Attributes:
        default_limit: ``LIMIT`` added to a query that has none.
        max_limit: Largest ``LIMIT``, and most rows returned.
        max_nodes: Largest syntax tree the guard accepts.
        timeout_seconds: Wall-clock limit of one query.
        memory_limit_mb: DuckDB's memory limit for one query.
        threads: DuckDB threads for one query.
        worker_headroom_mb: Address space the query's process may grow by.
        max_result_mb: Largest result a query may return.
        max_concurrent: Queries running at once; read at start-up.

    """

    default_limit: Annotated[int, Field(gt=0)] = 100
    max_limit: Annotated[int, Field(gt=0, le=10_000)] = 1000
    max_nodes: Annotated[int, Field(gt=0)] = 2000
    timeout_seconds: Annotated[float, Field(gt=0, le=300)] = 10.0
    memory_limit_mb: Annotated[int, Field(ge=64)] = 256
    threads: Annotated[int, Field(gt=0, le=64)] = 2
    worker_headroom_mb: Annotated[int, Field(ge=128)] = 512
    max_result_mb: Annotated[int, Field(gt=0)] = 8
    max_concurrent: Annotated[int, Field(gt=0)] = 2

    @model_validator(mode="after")
    def _limits_agree(self) -> Self:
        if self.default_limit > self.max_limit:
            raise ValueError("default_limit must not exceed max_limit")
        return self


class HealthSettings(Settings):
    """When an answer carries a data caveat.

    Attributes:
        stale_after_seconds: Age of the last publish beyond which data is stale.
        max_dlq_zscore: Robust z-score of the dead-letter rate, as the runner
            scores it, beyond which the data is suspect.

    """

    stale_after_seconds: Annotated[float, Field(gt=0)] = 900.0
    max_dlq_zscore: Annotated[float, Field(gt=0)] = 3.5


class AgentSettings(Settings):
    """The whole settings file."""

    models: ModelsSettings
    classifiers: ClassifiersSettings = Field(default_factory=ClassifiersSettings)
    screen: ScreenSettings = Field(default_factory=ScreenSettings)
    ambiguity: AmbiguitySettings = Field(default_factory=AmbiguitySettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    generation: GenerationSettings = Field(default_factory=GenerationSettings)
    query: QuerySettings = Field(default_factory=QuerySettings)
    health: HealthSettings = Field(default_factory=HealthSettings)
