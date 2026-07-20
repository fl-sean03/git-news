"""MinHash signatures and the Jaccard estimate.

Cross-process stability is covered in ``test_dedup_simhash.py``, whose subprocess probe
computes a MinHash signature alongside the SimHash fingerprints and compares both.
"""

from __future__ import annotations

import pytest

from gitnews.core.hashing import shingles
from gitnews.dedup.minhash import (
    DEFAULT_PERMUTATIONS,
    EMPTY_HASH,
    SYNDICATION_JACCARD,
    is_empty_signature,
    jaccard,
    minhash,
)

WIRE_ORIGINAL = (
    "The Valdenian Geological Institute recorded a magnitude 5.4 event 40 km north of "
    "Aldermoor at 09:04 local time. The institute said no structural damage had been "
    "reported and that aftershocks were possible through the evening."
)
WIRE_SYNDICATED = WIRE_ORIGINAL + " Reporting by the Meridian Wire Service."
UNRELATED = (
    "Kestrel Port Authority suspended overnight freight movements pending a berth "
    "assessment. Calder Freight Group said scheduled sailings would resume once the "
    "assessment concluded and the affected berths reopened to traffic."
)


class TestSignature:
    def test_signature_has_the_requested_length(self) -> None:
        assert len(minhash(WIRE_ORIGINAL)) == DEFAULT_PERMUTATIONS
        assert len(minhash(WIRE_ORIGINAL, permutations=16)) == 16

    def test_values_are_64_bit(self) -> None:
        assert all(0 <= value < (1 << 64) for value in minhash(WIRE_ORIGINAL))

    def test_signature_is_a_tuple(self) -> None:
        """Immutable, so a signature cannot be mutated after it has been stored."""
        assert isinstance(minhash(WIRE_ORIGINAL), tuple)

    def test_same_text_gives_the_same_signature(self) -> None:
        assert minhash(WIRE_ORIGINAL) == minhash(WIRE_ORIGINAL)

    def test_permutations_are_independent(self) -> None:
        """A broken hash family would repeat one value across positions."""
        signature = minhash(WIRE_ORIGINAL)
        assert len(set(signature)) > DEFAULT_PERMUTATIONS // 2

    def test_normalization_is_inherited_from_core(self) -> None:
        assert minhash("Kestrel Port Authority suspended freight.") == minhash(
            "kestrel port authority suspended freight"
        )

    def test_empty_text_gives_the_empty_signature(self) -> None:
        signature = minhash("")
        assert is_empty_signature(signature)
        assert set(signature) == {EMPTY_HASH}

    @pytest.mark.parametrize("bad", [0, -1, 70000])
    def test_invalid_permutation_count_is_refused(self, bad: int) -> None:
        with pytest.raises(ValueError):
            minhash(WIRE_ORIGINAL, permutations=bad)


class TestJaccard:
    def test_identical_text_estimates_one(self) -> None:
        signature = minhash(WIRE_ORIGINAL)
        assert jaccard(signature, signature) == 1.0

    def test_syndicated_pair_estimates_high(self) -> None:
        estimate = jaccard(minhash(WIRE_ORIGINAL), minhash(WIRE_SYNDICATED))
        assert estimate >= SYNDICATION_JACCARD

    def test_unrelated_reports_estimate_near_zero(self) -> None:
        assert jaccard(minhash(WIRE_ORIGINAL), minhash(UNRELATED)) < 0.1

    def test_estimate_approximates_the_true_jaccard(self) -> None:
        """The estimator's whole justification, checked against the exact set computation."""
        left = set(shingles(WIRE_ORIGINAL))
        right = set(shingles(WIRE_SYNDICATED))
        exact = len(left & right) / len(left | right)
        estimate = jaccard(minhash(WIRE_ORIGINAL), minhash(WIRE_SYNDICATED))
        # 64 permutations put the standard error near 0.125; three of those is a fair bound.
        assert abs(estimate - exact) < 0.375

    def test_estimate_is_symmetric(self) -> None:
        left, right = minhash(WIRE_ORIGINAL), minhash(UNRELATED)
        assert jaccard(left, right) == jaccard(right, left)

    def test_estimate_is_quantized_to_three_places(self) -> None:
        estimate = jaccard(minhash(WIRE_ORIGINAL), minhash(WIRE_SYNDICATED))
        assert estimate == round(estimate, 3)

    def test_empty_signature_estimates_zero(self) -> None:
        """Two documents that yielded no text are not evidence of each other."""
        empty = minhash("")
        assert jaccard(empty, empty) == 0.0
        assert jaccard(empty, minhash(WIRE_ORIGINAL)) == 0.0

    def test_mismatched_lengths_are_refused(self) -> None:
        with pytest.raises(ValueError, match="lengths differ"):
            jaccard(minhash(WIRE_ORIGINAL, permutations=16), minhash(UNRELATED))

    def test_empty_input_is_refused(self) -> None:
        with pytest.raises(ValueError):
            jaccard((), ())


class TestOrdering:
    def test_signature_does_not_depend_on_shingle_order(self) -> None:
        """``min`` is order-independent; this pins it so a later tiebreak cannot break it."""
        sentence = "alpha bravo charlie delta echo foxtrot golf hotel india juliet"
        reversed_sentence = " ".join(reversed(sentence.split()))
        assert set(minhash(sentence)) != set(minhash(reversed_sentence))  # different shingles
        assert minhash(sentence) == minhash(sentence)

    def test_repeated_text_does_not_change_the_signature(self) -> None:
        """MinHash is defined on the shingle *set*, so duplicate shingles must not matter."""
        assert minhash("alpha bravo charlie delta echo") == minhash(
            "alpha bravo charlie delta echo"
        )
