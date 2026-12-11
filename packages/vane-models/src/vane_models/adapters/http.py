"""Shared JSON-over-HTTP client that translates failures into model errors."""

import json
from collections.abc import Mapping

import httpx

from vane_models.domain.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)
from vane_models.domain.urls import validate_http_url

DEFAULT_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_ERROR_SNIPPET_CHARS = 200
_STATUS_REDIRECT = 300
_STATUS_RATE_LIMITED = 429
_STATUS_SERVER_ERROR = 500


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None


def _snippet(body: bytes) -> str:
    return body.decode("utf-8", errors="replace")[:_ERROR_SNIPPET_CHARS]


class JsonHttp:
    """POSTs JSON objects and returns JSON objects, with bounded reads.

    Every ``httpx`` failure and every non-2xx status is translated into a
    ``ModelError``; no ``httpx`` exception escapes ``post``.
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float,
        headers: Mapping[str, str] | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Create the client.

        Args:
            base_url: http(s) URL that request paths are appended to.
            timeout_seconds: Timeout for connect, read, write and pool.
            headers: Headers sent with every request (for example credentials).
            max_response_bytes: Largest response body that will be read.
            transport: Replacement transport, used by tests.

        Raises:
            ValueError: ``base_url`` is not an http(s) URL.

        """
        self._base_url = validate_http_url(base_url)
        self._max_bytes = max_response_bytes
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers=dict(headers or {}),
            transport=transport,
        )

    def post(self, path: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Send ``payload`` to ``path`` and return the JSON object in the reply."""
        try:
            with self._client.stream("POST", self._base_url + path, json=payload) as response:
                body = self._read(response)
        except httpx.TimeoutException as error:
            raise ModelTimeoutError("the provider did not answer in time") from error
        except httpx.TransportError as error:
            raise ProviderUnavailableError(f"cannot reach the provider: {error}") from error
        self._raise_for_status(response, body)
        return self._parse(body)

    def _read(self, response: httpx.Response) -> bytes:
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > self._max_bytes:
                raise ModelOutputError(f"response exceeds {self._max_bytes} bytes")
            chunks.append(chunk)
        return b"".join(chunks)

    def _raise_for_status(self, response: httpx.Response, body: bytes) -> None:
        status = response.status_code
        if status < _STATUS_REDIRECT:
            return
        message = f"provider answered {status}: {_snippet(body)}"
        if status == _STATUS_RATE_LIMITED:
            raise ProviderRateLimitedError(message, retry_after=_retry_after(response))
        if status >= _STATUS_SERVER_ERROR:
            raise ProviderUnavailableError(message)
        raise ProviderRequestError(message, status_code=status)

    def _parse(self, body: bytes) -> Mapping[str, object]:
        try:
            parsed = json.loads(body)
        except ValueError as error:
            raise ModelOutputError("provider reply is not valid JSON") from error
        if not isinstance(parsed, dict):
            raise ModelOutputError("provider reply is not a JSON object")
        return parsed
