"""SimHash fingerprints, and the cross-process stability that is the point of the module.

``TestCrossProcessStability`` is not a formality. A SimHash built on Python's builtin ``hash()``
passes every other test in this file and still produces a different fingerprint on every run,
because ``hash()`` is salted per process. That failure is invisible in-process and shows up
later as independence groups that reshuffle between builds. So the test genuinely runs Python
in subprocesses with conflicting ``PYTHONHASHSEED`` values and compares the bytes.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from gitnews.dedup.simhash import (
    BITS,
    EMPTY_FINGERPRINT,
    NEAR_DUPLICATE_DISTANCE,
    hamming_distance,
    near_duplicate,
    simhash,
    simhash_from_hex,
    simhash_hex,
    similarity,
)

SRC_DIR = Path(__file__).resolve().parents[2] / "src"

# The syndicated pair: one wire report and a subscriber's lightly-edited run of it. Fixture
# world only -- no real organization appears (BUILD_PLAN §2.10).
WIRE_ORIGINAL = (
    "The Valdenian Geological Institute recorded a magnitude 5.4 event 40 km north of "
    "Aldermoor at 09:04 local time. The institute said no structural damage had been "
    "reported and that aftershocks were possible through the evening."
)
WIRE_SYNDICATED = (
    "The Valdenian Geological Institute recorded a magnitude 5.4 event 40 km north of "
    "Aldermoor at 09:04 local time. The institute said no structural damage had been "
    "reported and that aftershocks were possible through the evening. Reporting by the "
    "Meridian Wire Service."
)
UNRELATED = (
    "Kestrel Port Authority suspended overnight freight movements pending a berth "
    "assessment. Calder Freight Group said scheduled sailings would resume once the "
    "assessment concluded and the affected berths reopened to traffic."
)


class TestFingerprint:
    def test_fingerprint_is_64_bits(self) -> None:
        value = simhash(WIRE_ORIGINAL)
        assert 0 <= value < (1 << BITS)

    def test_same_text_gives_the_same_fingerprint(self) -> None:
        assert simhash(WIRE_ORIGINAL) == simhash(WIRE_ORIGINAL)

    def test_normalization_is_inherited_from_core(self) -> None:
        """Casing and punctuation fold away before shingling, so typographic edits are free."""
        assert simhash("Kestrel Port Authority suspended freight.") == simhash(
            "kestrel port authority suspended freight"
        )

    def test_empty_text_has_the_empty_fingerprint(self) -> None:
        assert simhash("") == EMPTY_FINGERPRINT
        assert simhash("   ") == EMPTY_FINGERPRINT

    def test_hex_round_trip(self) -> None:
        value = simhash(WIRE_ORIGINAL)
        rendered = simhash_hex(value)
        assert len(rendered) == 16
        assert rendered == rendered.lower()
        assert simhash_from_hex(rendered) == value

    @pytest.mark.parametrize("bad", ["", "xyz", "g" * 16, "0" * 15])
    def test_bad_hex_is_refused(self, bad: str) -> None:
        with pytest.raises(ValueError):
            simhash_from_hex(bad)


class TestHammingDistance:
    def test_identical_fingerprints_are_distance_zero(self) -> None:
        assert hamming_distance(0xDEADBEEF, 0xDEADBEEF) == 0

    def test_opposite_fingerprints_are_distance_64(self) -> None:
        assert hamming_distance(0, (1 << BITS) - 1) == BITS

    def test_single_bit_difference(self) -> None:
        assert hamming_distance(0b1010, 0b1011) == 1

    @pytest.mark.parametrize("bad", [-1, 1 << 64, "0", None, True])
    def test_out_of_range_values_are_refused(self, bad: object) -> None:
        with pytest.raises((ValueError, TypeError)):
            hamming_distance(bad, 0)  # type: ignore[arg-type]


class TestNearDuplicate:
    def test_syndicated_pair_is_detected(self) -> None:
        """The case the whole module exists for: one wire story, run twice."""
        distance = hamming_distance(simhash(WIRE_ORIGINAL), simhash(WIRE_SYNDICATED))
        assert distance <= NEAR_DUPLICATE_DISTANCE, (
            f"syndicated pair measured {distance} bits apart, above the "
            f"{NEAR_DUPLICATE_DISTANCE}-bit threshold"
        )
        assert near_duplicate(simhash(WIRE_ORIGINAL), simhash(WIRE_SYNDICATED))

    def test_unrelated_reports_are_not_near_duplicates(self) -> None:
        assert not near_duplicate(simhash(WIRE_ORIGINAL), simhash(UNRELATED))

    def test_unrelated_reports_are_far_apart(self) -> None:
        """A comfortable margin, not a near miss -- the threshold should not be load-bearing."""
        distance = hamming_distance(simhash(WIRE_ORIGINAL), simhash(UNRELATED))
        assert distance > 3 * NEAR_DUPLICATE_DISTANCE

    def test_empty_fingerprint_never_matches(self) -> None:
        """Two documents that yielded no text are not evidence of each other."""
        assert not near_duplicate(EMPTY_FINGERPRINT, EMPTY_FINGERPRINT)
        assert not near_duplicate(EMPTY_FINGERPRINT, simhash(WIRE_ORIGINAL))
        assert not near_duplicate(simhash(WIRE_ORIGINAL), EMPTY_FINGERPRINT)

    def test_threshold_is_configurable(self) -> None:
        far = hamming_distance(simhash(WIRE_ORIGINAL), simhash(UNRELATED))
        assert near_duplicate(simhash(WIRE_ORIGINAL), simhash(UNRELATED), threshold=far)

    def test_negative_threshold_is_refused(self) -> None:
        with pytest.raises(ValueError):
            near_duplicate(1, 2, threshold=-1)


class TestSimilarity:
    def test_identical_text_scores_one(self) -> None:
        value = simhash(WIRE_ORIGINAL)
        assert similarity(value, value) == 1.0

    def test_opposite_fingerprints_score_zero(self) -> None:
        assert similarity(0, (1 << BITS) - 1) == 0.0

    def test_score_is_quantized_to_three_places(self) -> None:
        value = similarity(simhash(WIRE_ORIGINAL), simhash(UNRELATED))
        assert value == round(value, 3)

    def test_syndicated_pair_scores_higher_than_an_unrelated_one(self) -> None:
        assert similarity(simhash(WIRE_ORIGINAL), simhash(WIRE_SYNDICATED)) > similarity(
            simhash(WIRE_ORIGINAL), simhash(UNRELATED)
        )


class TestThresholdCalibration:
    """The measurements the two thresholds were set from.

    These are the numbers cited in the :data:`NEAR_DUPLICATE_DISTANCE` and
    :data:`gitnews.dedup.syndication.SYNDICATION_DISTANCE` docstrings. Asserting them here
    means a change to shingling, normalization, or the hash family cannot quietly invalidate
    the reasoning behind the constants -- the test fails and the docstring gets revisited.
    """

    #: Edits a syndication subscriber actually makes, with the distance each measured.
    SUBSCRIBER_EDITS = {
        "byline appended": (WIRE_ORIGINAL + " Reporting by the Meridian Wire Service.", 7),
        "short byline": (WIRE_ORIGINAL + " — Meridian Wire Service", 4),
        "lede localized": ("MERIDIA — " + WIRE_ORIGINAL, 7),
        "house headline added": (
            "Aldermoor quake: " + WIRE_ORIGINAL + " Reporting by the Meridian Wire Service.",
            5,
        ),
        "one word substituted": (WIRE_ORIGINAL.replace("possible", "likely"), 12),
        "copyright footer": (
            WIRE_ORIGINAL + " Copyright 2026. All rights reserved. Terms of use apply.",
            14,
        ),
    }

    @pytest.mark.parametrize("label", sorted(SUBSCRIBER_EDITS))
    def test_measured_distances_have_not_drifted(self, label: str) -> None:
        variant, expected = self.SUBSCRIBER_EDITS[label]
        assert hamming_distance(simhash(WIRE_ORIGINAL), simhash(variant)) == expected

    @pytest.mark.parametrize("label", sorted(SUBSCRIBER_EDITS))
    def test_every_subscriber_edit_is_caught_by_the_syndication_threshold(
        self, label: str
    ) -> None:
        from gitnews.dedup.syndication import SYNDICATION_DISTANCE

        variant, _ = self.SUBSCRIBER_EDITS[label]
        assert near_duplicate(
            simhash(WIRE_ORIGINAL), simhash(variant), threshold=SYNDICATION_DISTANCE
        )

    def test_unrelated_reports_stay_far_outside_the_syndication_threshold(self) -> None:
        """The gap is what makes a fixed threshold defensible at all."""
        from gitnews.dedup.syndication import SYNDICATION_DISTANCE

        distance = hamming_distance(simhash(WIRE_ORIGINAL), simhash(UNRELATED))
        assert distance >= SYNDICATION_DISTANCE + 15

    def test_punctuation_only_edits_are_free(self) -> None:
        """Normalization absorbs them before shingling, so they cost zero bits."""
        assert hamming_distance(
            simhash(WIRE_ORIGINAL), simhash(WIRE_ORIGINAL.replace(".", " ."))
        ) == 0

    def test_thresholds_are_ordered(self) -> None:
        from gitnews.dedup.syndication import SYNDICATION_DISTANCE

        assert NEAR_DUPLICATE_DISTANCE < SYNDICATION_DISTANCE < BITS // 2


#: Run in a subprocess. Prints one fingerprint per line, plus a witness that ``hash()`` really
#: does differ between the runs -- without that witness a passing test could just mean the two
#: subprocesses happened to get the same seed, which would prove nothing.
_PROBE = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, {src!r})
    from gitnews.dedup.simhash import simhash, simhash_hex
    from gitnews.dedup.minhash import minhash

    texts = {texts!r}
    for text in texts:
        print(simhash_hex(simhash(text)))
    print(",".join(str(v) for v in minhash(texts[0])[:8]))
    print("builtin_hash", hash("gitnews"))
    """
)


def _fingerprints_under_seed(seed: str) -> list[str]:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    script = _PROBE.format(src=str(SRC_DIR), texts=[WIRE_ORIGINAL, WIRE_SYNDICATED, UNRELATED])
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return result.stdout.strip().splitlines()


class TestCrossProcessStability:
    """The bug this module is built to prevent, tested the only way that actually proves it."""

    def test_fingerprints_are_identical_under_different_hash_seeds(self) -> None:
        first = _fingerprints_under_seed("0")
        second = _fingerprints_under_seed("12345")

        witness_a = first[-1]
        witness_b = second[-1]
        assert witness_a != witness_b, (
            "PYTHONHASHSEED had no effect on builtin hash() in these subprocesses, so this "
            "test could not have detected seed-dependent fingerprints. Check the harness."
        )

        assert first[:-1] == second[:-1], (
            "SimHash/MinHash output changed with PYTHONHASHSEED. Something in the fingerprint "
            "path is using builtin hash() instead of hashlib; stored fingerprints would stop "
            "matching their documents between builds."
        )

    def test_fingerprints_match_the_in_process_values(self) -> None:
        """Subprocess output must also equal what this process computes."""
        emitted = _fingerprints_under_seed("999")
        expected = [
            simhash_hex(simhash(WIRE_ORIGINAL)),
            simhash_hex(simhash(WIRE_SYNDICATED)),
            simhash_hex(simhash(UNRELATED)),
        ]
        assert emitted[:3] == expected
