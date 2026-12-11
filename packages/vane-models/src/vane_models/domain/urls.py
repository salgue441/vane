"""Validation of provider base URLs."""

from urllib.parse import urlsplit

_SCHEMES = frozenset({"http", "https"})


def validate_http_url(url: str) -> str:
    """Return ``url`` without a trailing slash if it is an http(s) URL with a host.

    Raises:
        ValueError: The scheme is not http or https, or the host is missing.

    """
    parts = urlsplit(url)
    if parts.scheme not in _SCHEMES or not parts.netloc:
        raise ValueError("base_url must be an http or https URL with a host")
    return url.rstrip("/")
