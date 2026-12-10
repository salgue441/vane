"""Base class for service settings."""

from pydantic import BaseModel, ConfigDict


class Settings(BaseModel):
    """An immutable, strictly validated settings snapshot.

    Unknown keys are rejected so that a typo in a settings file is an error
    rather than a silently ignored line.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
