"""Base class for stream contracts."""

from pydantic import BaseModel, ConfigDict


class Contract(BaseModel):
    """An immutable, strictly validated record of one stream version.

    Unknown fields are rejected and types are never coerced, so a record is
    either exactly what the contract says or it is a violation. Validation
    errors never echo the offending value, so sensitive data in a rejected
    payload does not reach logs.
    """

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        hide_input_in_errors=True,
    )
