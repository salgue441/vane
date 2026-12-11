"""Outcome of one transformation build."""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class BuildResult:
    """What a build produced.

    Attributes:
        success: Whether every model and test passed.
        error: Why the build failed; ``None`` on success.
        row_counts: Rows per Gold model; empty unless the build succeeded.

    """

    success: bool
    error: str | None = None
    row_counts: Mapping[str, int] = field(default_factory=dict)
