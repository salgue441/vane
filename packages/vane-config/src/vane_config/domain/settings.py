"""Base class for service settings."""

from pydantic import BaseModel, ConfigDict


class Settings(BaseModel):
    """An immutable, strictly validated settings snapshot.

    Unknown keys are rejected so that a typo in a settings file is an error
    rather than a silently ignored line. Validation errors never echo the
    offending value, so a secret pasted into the wrong field does not reach
    logs.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)
