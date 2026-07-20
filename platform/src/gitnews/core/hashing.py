"""Content hashing and text fingerprinting.

Two jobs, deliberately kept apart:

**Integrity** -- :func:`content_hash` identifies a byte sequence exactly. Used for raw
document immutability (§9.3) and build integrity metadata (§16.1).

**Fingerprinting** -- :func:`normalize_text` and :func:`shingles` feed near-duplicate
detection. Detecting that ten outlets ran one wire story requires comparing their text
(§10.1), but the public repository may not republish that text (§25.1). The resolution
throughout is that fingerprints are public and text is not (ADR-0013).

Hashes are prefixed with their algorithm so a future migration is legible in the data
rather than inferred from string length.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Final

__all__ = [
    "content_hash",
    "span_hash",
    "normalize_text",
    "shingles",
    "token_stream",
]

_WHITESPACE: Final = re.compile(r"\s+")
_PUNCT: Final = re.compile(r"[^\w\s]", re.UNICODE)


def content_hash(data: str | bytes) -> str:
    """Full SHA-256 of exact content, algorithm-prefixed."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def span_hash(text: str) -> str:
    """Short digest locating an evidence span without reproducing it.

    A claim records *where* its support sits in a source document. Publishing the span text
    itself would exceed quotation limits for most sources, so the public record carries a
    truncated digest: enough to verify a span you already hold, not enough to reconstruct
    one you do not.
    """
    digest = hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()
    return f"sha256-16:{digest[:16]}"


def normalize_text(text: str) -> str:
    """Fold text to a comparison form.

    NFKC, casefold, strip punctuation, collapse whitespace. Deliberately aggressive: the
    goal is for a syndicated copy that differs only in typographic quotes, casing, or a
    trailing byline to fold onto the same fingerprint as its original.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    folded = _PUNCT.sub(" ", folded)
    return _WHITESPACE.sub(" ", folded).strip()


def token_stream(text: str) -> list[str]:
    """Normalized whitespace-delimited tokens."""
    normalized = normalize_text(text)
    return normalized.split(" ") if normalized else []


def shingles(text: str, width: int = 5) -> list[str]:
    """Overlapping word n-grams, in order.

    Order is preserved rather than returning a set: set iteration order varies across
    processes, and anything feeding a published artifact has to be reproducible.
    """
    if width < 1:
        raise ValueError(f"shingle width must be >= 1, got {width}")
    tokens = token_stream(text)
    if len(tokens) < width:
        return [" ".join(tokens)] if tokens else []
    return [" ".join(tokens[i : i + width]) for i in range(len(tokens) - width + 1)]
