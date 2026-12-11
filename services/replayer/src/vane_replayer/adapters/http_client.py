"""HTTP client over the standard library.

``urllib`` is enough here: two GET requests, one of them following a redirect
to the archive, with no connection pooling or retries to manage. It keeps the
replayer free of an HTTP dependency.
"""

import json
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

type Opener = Callable[[Request, float], IO[bytes]]

_TIMEOUT_SECONDS = 60.0


def _open(request: Request, timeout: float) -> IO[bytes]:  # pragma: no cover - network call
    response: IO[bytes] = urlopen(request, timeout=timeout)  # noqa: S310 - scheme is checked
    return response


class UrllibHttpClient:
    """Fetches JSON and files over HTTPS with a fixed ``User-Agent``."""

    def __init__(self, user_agent: str, opener: Opener = _open) -> None:
        """Send ``user_agent`` with every request; ``opener`` is replaceable in tests."""
        self._user_agent = user_agent
        self._opener = opener

    def _request(self, url: str) -> IO[bytes]:
        if urlsplit(url).scheme != "https":
            raise ValueError(f"only https URLs are fetched, got {url!r}")
        request = Request(url, headers={"User-Agent": self._user_agent})  # noqa: S310 - https only
        return self._opener(request, _TIMEOUT_SECONDS)

    def get_json(self, url: str) -> Mapping[str, object]:
        """GET a URL and parse the body as a JSON object.

        Raises:
            ValueError: the URL is not https, or the body is not a JSON object.

        """
        with self._request(url) as response:
            payload = json.load(response)
        if not isinstance(payload, dict):
            raise ValueError(f"expected a JSON object from {url}")
        return payload

    def download(self, url: str, destination: Path) -> None:
        """GET a URL, following redirects, and stream the body to ``destination``."""
        with self._request(url) as response, destination.open("wb") as out:
            shutil.copyfileobj(response, out)
