"""Dead-letter counter for deployments without an object store."""

from collections.abc import Mapping


class NullDlqCounter:
    """Reports no dead-letter records."""

    def counts(self) -> Mapping[str, int]:
        """Return an empty mapping."""
        return {}
