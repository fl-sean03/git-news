"""Core primitives shared by every stage of the pipeline.

Identity, time, canonical serialization, and hashing are contracts rather than utilities:
if two components disagree about any of them, the disagreement surfaces as a corrupted
public artifact rather than an exception. They live here, are defined once, and are
imported everywhere.
"""

from __future__ import annotations

from gitnews.core.canonical import (
    RANK_CHANGE_THRESHOLD,
    SCORE_PLACES,
    canonical_json,
    canonical_jsonl,
    clamp,
    score,
    sorted_records,
    stable_unique,
    write_json,
    write_jsonl,
    write_text,
)
from gitnews.core.hashing import (
    content_hash,
    normalize_text,
    shingles,
    span_hash,
    token_stream,
)
from gitnews.core.ids import (
    ID_RE,
    PREFIXES,
    InvalidIdentifier,
    encode_ulid,
    is_valid_id,
    make_id,
    new_id,
    new_ulid,
    prefix_of,
    validate_id,
)
from gitnews.core.timefmt import (
    TIMESTAMP_RE,
    InvalidTimestamp,
    format_ts,
    from_epoch_ms,
    hours_between,
    is_valid_ts,
    parse_ts,
    shift,
    to_epoch_ms,
    validate_ts,
)

__all__ = [
    "SCORE_PLACES",
    "RANK_CHANGE_THRESHOLD",
    "score",
    "clamp",
    "canonical_json",
    "canonical_jsonl",
    "write_json",
    "write_jsonl",
    "write_text",
    "sorted_records",
    "stable_unique",
    "content_hash",
    "span_hash",
    "normalize_text",
    "shingles",
    "token_stream",
    "ID_RE",
    "PREFIXES",
    "InvalidIdentifier",
    "encode_ulid",
    "new_ulid",
    "new_id",
    "make_id",
    "is_valid_id",
    "validate_id",
    "prefix_of",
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
