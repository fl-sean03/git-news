"""64-bit SimHash over token shingles.

Dev guide §10.1 needs a similarity measure that survives the edits syndication actually makes
to a wire story -- a localized lede, an added byline, a house-style rewrite of the headline --
while still separating two genuinely different reports. SimHash gives that: the fingerprint of
a lightly-edited document differs from the original in a handful of bits, so
"near-duplicate" becomes a threshold on Hamming distance rather than a fuzzy judgement.

**Tokens are hashed with BLAKE2b, never with the builtin ``hash()``.**

This is the whole reason the module exists in this shape. Python randomizes ``hash()`` for
``str`` per process unless ``PYTHONHASHSEED`` is fixed, so a SimHash built on ``hash()``
would give a different fingerprint on every run. Stored fingerprints would stop matching the
documents they came from, independence groups would reshuffle between builds, and the
byte-identical-rebuild gate (guide §16.2, ADR-0005) would fail intermittently -- the worst
possible way to fail, because it looks like flakiness rather than a bug. ``hashlib`` is
seed-independent by construction. ``tests/unit/test_dedup_simhash.py`` runs this module in two
subprocesses with different ``PYTHONHASHSEED`` values and asserts identical output.

Fingerprints are publishable; the text they were built from is not (ADR-0013). A 64-bit
fingerprint of a 5-gram shingle set does not reconstruct the document -- that asymmetry is
what lets the independence claim be auditable without the repository mirroring its sources.
"""

from __future__ import annotations

import hashlib
from typing import Final

from gitnews.core.canonical import score
from gitnews.core.hashing import shingles

__all__ = [
    "BITS",
    "EMPTY_FINGERPRINT",
    "NEAR_DUPLICATE_DISTANCE",
    "SHINGLE_WIDTH",
    "hamming_distance",
    "near_duplicate",
    "simhash",
    "simhash_from_hex",
    "simhash_hex",
    "similarity",
]

#: Fingerprint width. 64 bits is the size the near-duplicate literature is calibrated for,
#: and it fits a single machine word.
BITS: Final = 64

#: Shingle width fed to :func:`gitnews.core.hashing.shingles`. Matches that function's own
#: default; restated here because changing it changes every stored fingerprint.
SHINGLE_WIDTH: Final = 5

#: Hamming distance at or below which two fingerprints are called near-duplicates.
#:
#: **Decided here** -- BUILD_PLAN §2 pins no dedup threshold -- and measured rather than
#: inherited. The familiar k=3 convention comes from Manku, Jain & Das Sarma (WWW 2007), and
#: it does **not** transfer to this corpus: it is calibrated on web pages carrying thousands
#: of shingles, where one edit moves a handful of bits. A news document is short. At the ~33
#: shingles of the fixture wire story, a five-token byline is 15% of the entire feature set,
#: and ``test_dedup_simhash.py`` measures that edit at 7 bits -- more than twice k=3. Adopting
#: 3 here would miss ordinary syndication, which is the error direction this system cannot
#: afford (see :data:`gitnews.dedup.syndication.SYNDICATION_DISTANCE`).
#:
#: 8 spans the formatting-and-byline band measured on the fixture pair (0-7 bits) with a bit
#: of margin, while a random pair lands inside it with probability 2.8e-10 -- one in 3.6
#: billion. This constant answers "is this the same document"; the looser syndication
#: threshold answers "is this the same wire text, however the subscriber dressed it".
#:
#: Not a phase-3 calibration. Guide §29's Phase 3 gate requires a labelled benchmark at scale,
#: which this build does not have and does not claim.
NEAR_DUPLICATE_DISTANCE: Final = 8

#: Personalization string binding fingerprints to this application (BLAKE2b allows 16 bytes).
#: Domain separation keeps SimHash and MinHash from sharing a hash family, so a collision in
#: one cannot correlate with a collision in the other.
_PERSON: Final = b"gitnews-simhash"

_MASK: Final = (1 << BITS) - 1

#: The fingerprint of a document with no extractable tokens.
EMPTY_FINGERPRINT: Final = 0


def _feature_hash(feature: str) -> int:
    """Seed-independent 64-bit hash of one shingle."""
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8, person=_PERSON).digest()
    return int.from_bytes(digest, "big")


def simhash(text: str, *, width: int = SHINGLE_WIDTH) -> int:
    """Fingerprint ``text`` as a 64-bit integer.

    Every shingle votes on every bit: +1 if the shingle's hash has that bit set, -1 if not.
    The output bit is 1 where the vote came out positive. Documents sharing most of their
    shingles therefore share most of their bits.

    Ties (a bit with an exactly-zero vote) resolve to 0 rather than to a coin flip -- a
    deterministic function cannot flip coins, and the alternative would break rebuild
    reproducibility for any text with an even shingle count.

    Returns :data:`EMPTY_FINGERPRINT` for text with no tokens.
    """
    features = shingles(text, width)
    if not features:
        return EMPTY_FINGERPRINT

    votes = [0] * BITS
    for feature in features:
        value = _feature_hash(feature)
        for bit in range(BITS):
            votes[bit] += 1 if (value >> bit) & 1 else -1

    fingerprint = 0
    for bit in range(BITS):
        if votes[bit] > 0:
            fingerprint |= 1 << bit
    return fingerprint


def simhash_hex(fingerprint: int) -> str:
    """Render a fingerprint as 16 lower-case hex digits, for storage and diffs."""
    _check_fingerprint(fingerprint, "fingerprint")
    return f"{fingerprint:016x}"


def simhash_from_hex(value: str) -> int:
    """Parse a fingerprint rendered by :func:`simhash_hex`."""
    if not isinstance(value, str) or len(value) != 16:
        raise ValueError(f"expected 16 hex digits, got {value!r}")
    try:
        return int(value, 16)
    except ValueError as exc:
        raise ValueError(f"not a hex fingerprint: {value!r}") from exc


def _check_fingerprint(value: int, name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"{name} must be an int, got {type(value).__name__}")
    if not 0 <= value <= _MASK:
        raise ValueError(f"{name} is not a {BITS}-bit fingerprint: {value}")


def hamming_distance(left: int, right: int) -> int:
    """Number of differing bits. 0 means identical, 64 means bitwise opposite."""
    _check_fingerprint(left, "left")
    _check_fingerprint(right, "right")
    return (left ^ right).bit_count()


def near_duplicate(
    left: int, right: int, *, threshold: int = NEAR_DUPLICATE_DISTANCE
) -> bool:
    """True when two fingerprints are within ``threshold`` bits of each other.

    An empty fingerprint is never a near-duplicate of anything, including another empty one.
    Two documents that yielded no text tell us nothing about each other, and the alternative
    -- distance 0, therefore duplicates -- would collapse every unparseable document in a
    batch into one independence group. The cost is that a real document whose fingerprint is
    genuinely 0 (probability 2⁻⁶⁴) is never matched; that trade is obviously correct.
    """
    if threshold < 0:
        raise ValueError(f"threshold must be >= 0, got {threshold}")
    if left == EMPTY_FINGERPRINT or right == EMPTY_FINGERPRINT:
        return False
    return hamming_distance(left, right) <= threshold


def similarity(left: int, right: int) -> float:
    """Bit agreement as a 0..1 score, quantized to the published precision.

    A readable companion to :func:`hamming_distance` for audit output. Bit agreement is not
    an estimate of Jaccard similarity -- use :func:`gitnews.dedup.minhash.jaccard` for that.
    """
    return score(1.0 - hamming_distance(left, right) / BITS)
