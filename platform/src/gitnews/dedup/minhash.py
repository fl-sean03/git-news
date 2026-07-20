"""MinHash signatures and Jaccard estimation.

SimHash and MinHash answer different questions, and the deduplicator wants both.
:mod:`gitnews.dedup.simhash` measures *bit agreement over a weighted feature vector* -- cheap,
fixed-size, good at "is this the same story lightly rewritten". MinHash estimates the
**Jaccard similarity of the shingle sets** directly, which is the quantity that actually means
"what fraction of this document's language is shared with that one". Jaccard is the number to
quote when a grouping decision has to be explained, because it has a plain-English reading
that Hamming distance does not.

Same hard requirement as SimHash: hashing is :mod:`hashlib`, never the builtin ``hash()``,
which is ``PYTHONHASHSEED``-randomized and would make signatures differ between processes.
See that module's docstring for why that particular bug is worth this much prose.

The permutation family is BLAKE2b keyed by ``salt=i``, rather than the usual ``(a·h + b) mod p``
trick over one base hash. A salted BLAKE2b per permutation is genuinely independent instead of
approximately independent, and at the batch sizes this system deduplicates -- tens to hundreds
of documents -- the extra hashing costs nothing worth optimizing.

Signatures are publishable, the text is not (ADR-0013).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Final

from gitnews.core.canonical import score, stable_unique
from gitnews.core.hashing import shingles

__all__ = [
    "DEFAULT_PERMUTATIONS",
    "EMPTY_HASH",
    "SHINGLE_WIDTH",
    "SYNDICATION_JACCARD",
    "is_empty_signature",
    "jaccard",
    "minhash",
]

#: Signature length. 64 permutations put the standard error of the Jaccard estimate at about
#: 1/√64 = 0.125 -- coarse for ranking, fine for the threshold test this feeds.
DEFAULT_PERMUTATIONS: Final = 64

#: Shingle width. Must match :data:`gitnews.dedup.simhash.SHINGLE_WIDTH`: the two fingerprints
#: describe the same feature set and are compared against the same documents.
SHINGLE_WIDTH: Final = 5

#: Jaccard at or above which two documents are considered to share their language.
#: **Decided here**; BUILD_PLAN §2 pins no dedup threshold. 0.7 is well clear of the noise
#: floor for a 64-permutation estimate while still catching a wire story that picked up a
#: localized lede. Advisory -- :mod:`gitnews.dedup.syndication` groups on SimHash distance
#: and uses this only where a Jaccard figure is available.
SYNDICATION_JACCARD: Final = 0.7

#: Signature value for a document with no extractable shingles. The maximum 64-bit integer,
#: because it is the identity element for ``min`` and therefore what an empty ``min`` would
#: have produced anyway.
EMPTY_HASH: Final = (1 << 64) - 1

_PERSON: Final = b"gitnews-minhash"

Signature = tuple[int, ...]


def _permuted_hash(feature: str, index: int) -> int:
    """Seed-independent 64-bit hash of one shingle under permutation ``index``."""
    return int.from_bytes(
        hashlib.blake2b(
            feature.encode("utf-8"),
            digest_size=8,
            person=_PERSON,
            salt=index.to_bytes(2, "big"),
        ).digest(),
        "big",
    )


def minhash(
    text: str,
    *,
    permutations: int = DEFAULT_PERMUTATIONS,
    width: int = SHINGLE_WIDTH,
) -> Signature:
    """Compute a MinHash signature for ``text``.

    Duplicate shingles are collapsed first, through
    :func:`gitnews.core.canonical.stable_unique` rather than ``set``: Jaccard is defined on
    sets, but set *iteration* order varies between processes and anything feeding a published
    artifact has to be reproducible (ADR-0005). The minimum is order-independent, so this is
    belt-and-braces -- and it is exactly the kind of belt that stops being braces when
    somebody later adds a tiebreak.

    Returns an all-:data:`EMPTY_HASH` signature for text with no shingles.
    """
    # Upper bound is the 2-byte salt the permutation family is keyed by.
    if not 1 <= permutations <= 0xFFFF:
        raise ValueError(f"permutations must be in 1..65535, got {permutations}")

    features = stable_unique(shingles(text, width))
    if not features:
        return tuple([EMPTY_HASH] * permutations)
    return tuple(
        min(_permuted_hash(feature, index) for feature in features)
        for index in range(permutations)
    )


def is_empty_signature(signature: Sequence[int]) -> bool:
    """True when a signature came from text with no extractable shingles."""
    return len(signature) > 0 and all(value == EMPTY_HASH for value in signature)


def jaccard(left: Sequence[int], right: Sequence[int]) -> float:
    """Estimate the Jaccard similarity of two shingle sets from their signatures.

    The estimator is the fraction of positions where the two signatures agree: each position
    agrees with probability exactly equal to the true Jaccard similarity.

    Returns ``0.0`` when either signature is empty, for the reason
    :func:`gitnews.dedup.simhash.near_duplicate` refuses empty fingerprints -- two documents
    that yielded no text are not evidence of each other.
    """
    if len(left) != len(right):
        raise ValueError(
            f"signature lengths differ: {len(left)} vs {len(right)}; "
            "signatures are only comparable under the same permutation family"
        )
    if not left:
        raise ValueError("cannot compare empty signatures")
    if is_empty_signature(left) or is_empty_signature(right):
        return 0.0
    matches = sum(1 for a, b in zip(left, right, strict=True) if a == b)
    return score(matches / len(left))
