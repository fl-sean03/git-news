"""Prefixed ULID identifiers.

Dev guide §8.2 is explicit: *"Do not generate identity solely from headlines. Headlines
change."* Identity is a ULID -- lexicographically sortable, creation-ordered, and entirely
independent of any mutable field. An event may be renamed, merged, corrected, or retracted
without its ID moving.

ULIDs are 128 bits rendered as 26 Crockford base32 characters: a 48-bit millisecond
timestamp followed by 80 bits of entropy. The alphabet omits ``I``, ``L``, ``O`` and ``U``
to avoid transcription ambiguity.
"""

from __future__ import annotations

import os
import re
from typing import Final

__all__ = [
    "ALPHABET",
    "PREFIXES",
    "ID_RE",
    "InvalidIdentifier",
    "encode_ulid",
    "decode_ulid_timestamp",
    "new_ulid",
    "new_id",
    "make_id",
    "is_valid_id",
    "validate_id",
    "prefix_of",
]

ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_DECODE: Final = {c: i for i, c in enumerate(ALPHABET)}

#: Every identifier namespace in the public contract. A prefix outside this set is a bug,
#: not an extension point -- adding one is a schema change (§8.6).
PREFIXES: Final = frozenset({"evt", "clm", "src", "pub", "upd", "bld", "doc", "cor"})

ULID_RE: Final = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
ID_RE: Final = re.compile(r"^(evt|clm|src|pub|upd|bld|doc|cor)_[0-9A-HJKMNP-TV-Z]{26}$")


class InvalidIdentifier(ValueError):
    """Raised when a string is not a well-formed prefixed ULID."""


def encode_ulid(timestamp_ms: int, entropy: bytes) -> str:
    """Render a ULID from an explicit timestamp and 10 entropy bytes.

    Taking both components as arguments is what makes fixture identifiers reproducible:
    golden tests pin them, so the same fixture corpus always yields the same IDs.
    """
    if not 0 <= timestamp_ms < (1 << 48):
        raise ValueError(f"timestamp_ms out of 48-bit range: {timestamp_ms}")
    if len(entropy) != 10:
        raise ValueError(f"entropy must be exactly 10 bytes, got {len(entropy)}")

    value = (timestamp_ms << 80) | int.from_bytes(entropy, "big")
    chars = []
    for _ in range(26):
        chars.append(ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def decode_ulid_timestamp(ulid: str) -> int:
    """Extract the millisecond timestamp encoded in a ULID."""
    if not ULID_RE.match(ulid):
        raise InvalidIdentifier(f"not a ULID: {ulid!r}")
    value = 0
    for char in ulid:
        value = (value << 5) | _DECODE[char]
    return value >> 80


def new_ulid(timestamp_ms: int) -> str:
    """Generate a ULID at ``timestamp_ms`` with fresh entropy.

    The timestamp is required rather than read from the clock: publisher code must never
    call ``now()`` (§16.2), and making the caller supply time keeps that rule enforceable.
    """
    return encode_ulid(timestamp_ms, os.urandom(10))


def make_id(prefix: str, ulid: str) -> str:
    """Join a namespace prefix and a ULID into a public identifier."""
    if prefix not in PREFIXES:
        raise InvalidIdentifier(f"unknown identifier prefix: {prefix!r}")
    if not ULID_RE.match(ulid):
        raise InvalidIdentifier(f"not a ULID: {ulid!r}")
    return f"{prefix}_{ulid}"


def new_id(prefix: str, timestamp_ms: int) -> str:
    """Generate a fresh prefixed identifier."""
    return make_id(prefix, new_ulid(timestamp_ms))


def is_valid_id(value: object, prefix: str | None = None) -> bool:
    """True when ``value`` is a well-formed identifier, optionally of a given namespace."""
    if not isinstance(value, str) or not ID_RE.match(value):
        return False
    return prefix is None or value.startswith(f"{prefix}_")


def validate_id(value: object, prefix: str | None = None) -> str:
    """Return ``value`` if it is a valid identifier, else raise."""
    if not is_valid_id(value, prefix):
        expected = f"{prefix}_<ULID>" if prefix else "<prefix>_<ULID>"
        raise InvalidIdentifier(f"expected {expected}, got {value!r}")
    return value  # type: ignore[return-value]


def prefix_of(identifier: str) -> str:
    """The namespace prefix of an identifier."""
    validate_id(identifier)
    return identifier.split("_", 1)[0]
