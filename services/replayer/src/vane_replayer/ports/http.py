"""Port for the HTTP requests the dump fetch needs."""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol


class HttpClient(Protocol):
    """Fetches JSON and files over HTTP, following redirects."""

    def get_json(self, url: str) -> Mapping[str, object]:
        """GET a URL and parse the body as a JSON object."""
        ...

    def download(self, url: str, destination: Path) -> None:
        """GET a URL and stream the body to ``destination``."""
        ...
