"""Errors raised across the agent's ports."""

from enum import StrEnum


class ExecutionErrorKind(StrEnum):
    """Why a query did not produce a result."""

    BINDER = "binder"
    SYNTAX = "syntax"
    TIMEOUT = "timeout"
    MEMORY = "memory"
    OTHER = "other"


class ExecutionError(Exception):
    """A query failed in the engine.

    Attributes:
        kind: The category the reflection step reacts to.
        message: What the engine said, safe to show to the model.

    """

    def __init__(self, kind: ExecutionErrorKind, message: str) -> None:
        """Create the error.

        Args:
            kind: The failure category.
            message: A description without file paths or other host details.

        """
        super().__init__(message)
        self.kind = kind
        self.message = message
