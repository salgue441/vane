"""Conversion of raw dump text into typed values.

The dump writes booleans as ``t``/``f``, durations as ``HH:MM:SS.fff`` and
missing values as empty strings.
"""

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

_DURATION = re.compile(r"(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?")
_MILLISECONDS = Decimal(1000)
_SECONDS_PER_MINUTE = 60
_SECONDS_PER_HOUR = 3600


def parse_bool(text: str) -> bool:
    """Parse ``t`` or ``f``.

    Raises:
        ValueError: the text is neither.

    """
    if text == "t":
        return True
    if text == "f":
        return False
    raise ValueError(f"not a boolean: {text!r}")


def parse_optional_bool(text: str) -> bool | None:
    """Parse ``t``/``f``, mapping the empty string to ``None``."""
    return parse_bool(text) if text else None


def parse_optional_int(text: str) -> int | None:
    """Parse an integer, mapping the empty string to ``None``."""
    return int(text) if text else None


def parse_optional_decimal(text: str) -> Decimal | None:
    """Parse an exact decimal, mapping the empty string to ``None``."""
    return Decimal(text) if text else None


def parse_optional_date(text: str) -> date | None:
    """Parse an ISO date, mapping the empty string to ``None``."""
    return date.fromisoformat(text) if text else None


def parse_optional_timestamp(text: str) -> datetime | None:
    """Parse a timezone-aware timestamp, mapping the empty string to ``None``.

    Raises:
        ValueError: the timestamp carries no timezone.

    """
    if not text:
        return None
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {text!r}")
    return value


def optional_text(text: str) -> str | None:
    """Map the empty string to ``None``."""
    return text or None


def parse_duration_ms(text: str) -> int | None:
    """Convert ``HH:MM:SS[.f...]`` to integer milliseconds.

    Fractions beyond milliseconds are rounded half up. The empty string maps
    to ``None``.

    Raises:
        ValueError: the text is not a valid duration.

    """
    if not text:
        return None
    match = _DURATION.fullmatch(text)
    if match is None:
        raise ValueError(f"not a duration: {text!r}")
    hours, minutes, seconds = (int(part) for part in match.groups()[:3])
    if minutes >= _SECONDS_PER_MINUTE or seconds >= _SECONDS_PER_MINUTE:
        raise ValueError(f"not a duration: {text!r}")
    whole = (hours * _SECONDS_PER_HOUR + minutes * _SECONDS_PER_MINUTE + seconds) * 1000
    fraction = Decimal(f"0.{match.group(4) or '0'}") * _MILLISECONDS
    return whole + int(fraction.quantize(Decimal(1), rounding=ROUND_HALF_UP))
