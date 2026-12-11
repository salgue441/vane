"""Port for the transformation build."""

from typing import Protocol

from vane_runner.domain.build import BuildResult


class Transformer(Protocol):
    """Builds the Gold models into a working database."""

    def build(self) -> BuildResult:
        """Run the build to completion.

        Expected failures (a model or test failed) are returned as an
        unsuccessful result, not raised. The working database must not be
        held open when this returns.
        """
        ...
