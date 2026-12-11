"""OpenF1 over HTTPS, inside the limits of its free tier.

Historical data needs no credentials. The free tier allows 3 requests a second
and 30 a minute, so requests start at least 2.1 seconds apart.
"""

import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import IO
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from vane_replayer.domain.openf1 import Record
from vane_replayer.ports.openf1 import OpenF1Error, Window
from vane_replayer.ports.time import Clock, Sleeper

logger = logging.getLogger(__name__)

BASE_URL = "https://api.openf1.org/v1/"
MIN_INTERVAL_SECONDS = 2.1
_ATTEMPTS = 6
_BACKOFF_SECONDS = 10.0
_TIMEOUT_SECONDS = 120.0
_NOT_FOUND = 404
_TOO_MANY = 429
_SERVER_ERROR = 500
_REFUSED = (401, 403)

type Opener = Callable[[Request, float], IO[bytes]]


def _open(request: Request, timeout: float) -> IO[bytes]:  # pragma: no cover - network call
    response: IO[bytes] = urlopen(request, timeout=timeout)  # noqa: S310 - fixed https base
    return response


def _moment(value: datetime) -> str:
    return quote(value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"))


def url_of(endpoint: str, params: Mapping[str, object], window: Window | None) -> str:
    """Build a request URL; OpenF1 writes comparisons into the query itself."""
    query = urlencode(params)
    if window:
        since, until = window
        query += f"&date%3E={_moment(since)}&date%3C{_moment(until)}"
    return f"{BASE_URL}{endpoint}?{query}"


class OpenF1Client:
    """Fetches records, pacing requests and retrying passing failures."""

    def __init__(
        self, user_agent: str, *, sleeper: Sleeper, clock: Clock, opener: Opener = _open
    ) -> None:
        """Send ``user_agent`` with every request; ``opener`` is replaceable in tests."""
        self._user_agent = user_agent
        self._sleeper = sleeper
        self._clock = clock
        self._opener = opener
        self._last: float | None = None

    def get(
        self, endpoint: str, params: Mapping[str, object], window: Window | None = None
    ) -> list[Record]:
        """Return the matching records; none at all is an empty list.

        Raises:
            OpenF1Error: The request was refused, was wrong, or kept failing.

        """
        url = url_of(endpoint, params, window)
        for attempt in range(1, _ATTEMPTS + 1):
            self._pace()
            try:
                return self._request(url)
            except HTTPError as error:
                if error.code == _NOT_FOUND:
                    return []
                self._judge(error, url)
                wait = float(error.headers.get("Retry-After") or _BACKOFF_SECONDS * attempt)
                failure = f"HTTP {error.code}"
            except (URLError, TimeoutError, ConnectionError) as error:
                wait, failure = _BACKOFF_SECONDS * attempt, str(error)
            if attempt < _ATTEMPTS:
                logger.warning("%s from OpenF1; retrying in %.0fs", failure, wait)
                self._sleeper.sleep(wait)
        raise OpenF1Error(f"gave up on {url} after {_ATTEMPTS} attempts: {failure}")

    def _pace(self) -> None:
        if self._last is not None:
            remaining = MIN_INTERVAL_SECONDS - (self._clock.monotonic() - self._last)
            if remaining > 0:
                self._sleeper.sleep(remaining)
        self._last = self._clock.monotonic()

    def _request(self, url: str) -> list[Record]:
        request = Request(url, headers={"User-Agent": self._user_agent})  # noqa: S310 - https base
        with self._opener(request, _TIMEOUT_SECONDS) as response:
            payload = json.load(response)
        if not isinstance(payload, list):
            raise OpenF1Error(f"expected a list from {url}")
        return payload

    @staticmethod
    def _judge(error: HTTPError, url: str) -> None:
        """Raise unless the failure is worth retrying."""
        if error.code in _REFUSED:
            raise OpenF1Error(
                f"OpenF1 refused {url} (HTTP {error.code}). Historical data is free without an "
                "account, but access may be limited to subscribers while a live session is "
                "running; try again after it ends."
            )
        if error.code != _TOO_MANY and error.code < _SERVER_ERROR:
            raise OpenF1Error(f"OpenF1 rejected {url}: HTTP {error.code}")
