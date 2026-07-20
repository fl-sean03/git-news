"""RFC 3339 timestamps, UTC, second precision.

One timestamp format exists in this system. Not "RFC 3339 with some flexibility" -- one
format, regex-enforced at the schema boundary and here:

    2026-07-19T18:40:03Z

No offsets other than ``Z``, no fractional seconds, no naive datetimes. Sub-second
precision is deliberately excluded: it is never editorially meaningful for a news event,
and admitting it would let two builds that mean the same instant produce different bytes.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Final

__all__ = [
    "TIMESTAMP_RE",
    "InvalidTimestamp",
    "format_ts",
    "parse_ts",
    "is_valid_ts",
    "validate_ts",
    "to_epoch_ms",
    "from_epoch_ms",
    "hours_between",
    "shift",
]

TIMESTAMP_RE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class InvalidTimestamp(ValueError):
    """Raised when a timestamp is absent, malformed, or not in canonical form."""


def format_ts(value: datetime) -> str:
    """Render an aware datetime as a canonical timestamp.

    Truncates toward the past rather than rounding, so a timestamp never advances past the
    instant it describes.
    """
    if value.tzinfo is None:
        raise InvalidTimestamp("refusing to format a naive datetime; attach a timezone")
    utc = value.astimezone(timezone.utc).replace(microsecond=0)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: str) -> datetime:
    """Parse a canonical timestamp into an aware UTC datetime."""
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        raise InvalidTimestamp(
            f"expected YYYY-MM-DDTHH:MM:SSZ, got {value!r}"
        )
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:  # e.g. 2026-02-30
        raise InvalidTimestamp(f"not a real calendar instant: {value!r}") from exc
    return parsed.replace(tzinfo=timezone.utc)


def is_valid_ts(value: object) -> bool:
    """True when ``value`` is a canonical timestamp string."""
    try:
        parse_ts(value)  # type: ignore[arg-type]
    except InvalidTimestamp:
        return False
    return True


def validate_ts(value: str) -> str:
    """Return ``value`` if canonical, else raise."""
    parse_ts(value)
    return value


def to_epoch_ms(value: str | datetime) -> int:
    """Milliseconds since the Unix epoch."""
    dt = parse_ts(value) if isinstance(value, str) else value
    if dt.tzinfo is None:
        raise InvalidTimestamp("refusing to convert a naive datetime")
    return int(dt.timestamp() * 1000)


def from_epoch_ms(millis: int) -> str:
    """Canonical timestamp for a Unix millisecond value."""
    return format_ts(datetime.fromtimestamp(millis / 1000, tz=timezone.utc))


def hours_between(earlier: str, later: str) -> float:
    """Hours from ``earlier`` to ``later``. Negative when ``later`` precedes ``earlier``."""
    return (parse_ts(later) - parse_ts(earlier)).total_seconds() / 3600.0


def shift(value: str, *, hours: float = 0.0, days: float = 0.0) -> str:
    """Canonical timestamp offset from ``value``. Used to build fixture timelines."""
    return format_ts(parse_ts(value) + timedelta(hours=hours, days=days))
