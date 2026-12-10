"""The dump listing published by the Jolpica API."""

from collections.abc import Mapping
from dataclasses import dataclass

LISTING_URL = "https://api.jolpi.ca/data/dumps/download/"
"""Lists the available dumps with their SHA-256 hashes."""


@dataclass(frozen=True, slots=True)
class DumpRelease:
    """A downloadable dump.

    Attributes:
        url: Where the zip archive is served; it may redirect.
        sha256: Hex SHA-256 of the archive, as published in the listing.

    """

    url: str
    sha256: str


def parse_listing(payload: Mapping[str, object]) -> DumpRelease:
    """Pick the delayed CSV dump out of the listing.

    The delayed dump needs no credentials; it lags the live data by about two
    weeks.

    Raises:
        ValueError: the listing does not describe a delayed CSV dump.

    """
    delayed = payload.get("delayed_dumps")
    entry = delayed.get("csv") if isinstance(delayed, Mapping) else None
    if not isinstance(entry, Mapping):
        raise ValueError("listing has no delayed CSV dump")
    url, sha256 = entry.get("download_url"), entry.get("file_hash")
    if not isinstance(url, str) or not isinstance(sha256, str):
        raise ValueError("listing entry lacks download_url or file_hash")
    return DumpRelease(url=url, sha256=sha256)
