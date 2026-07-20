"""The three pinned formulas and the rank-change threshold (BUILD_PLAN 2.8).

Every constant here is frozen contract, so these tests assert exact values rather than
properties wherever an exact value is published: the 36-hour half-life table in RANKING.md §6, the
0.01 threshold, and the [0.6, 1.0] freshness multiplier.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from gitnews.ranking.score import (
    CONFIDENCE_PENALTY_WEIGHT,
    DUPLICATION_PENALTY_WEIGHT,
    FRESHNESS_HALF_LIFE_HOURS,
    RANK_CHANGE_THRESHOLD,
    age_hours,
    exact_total,
    freshness,
    importance,
    penalty_terms,
    rank_changed,
    rank_score,
    weighted_terms,
)

BUILD_TIME = "2026-07-19T19:00:00Z"


def make_event(**overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "id": "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P",
        "version": 1,
        "status": "confirmed",
        "confidence": 1.0,
        "first_seen": "2026-07-19T12:00:00Z",
        "last_updated": "2026-07-19T15:00:00Z",
        "topics": ["world"],
        "locations": ["XA"],
        "entities": [],
        "claims": [],
        "sources": [],
    }
    event.update(overrides)
    return event


def full_hints(value: float, **overrides: float) -> dict[str, float]:
    hints = {
        name: value
        for name in (
            "affected_population",
            "economic_consequence",
            "escalation_potential",
            "geographic_scope",
            "institutional_consequence",
            "irreversibility",
            "novelty",
            "persistence",
            "policy_significance",
            "scientific_significance",
            "security_consequence",
        )
    }
    hints.update(overrides)
    return hints


# --------------------------------------------------------------------------------------
# importance
# --------------------------------------------------------------------------------------


def test_all_features_one_and_no_penalties_gives_exactly_one() -> None:
    """Weights sum to 1.00, so a maximal feature vector lands on 1.0 without the clamp acting."""
    event = make_event(confidence=1.0, ranking_hints=full_hints(1.0, duplication_ratio=0.0))
    assert importance(event) == 1.0
    assert exact_total(event) == Decimal("1.00")


def test_all_features_zero_gives_zero_and_the_clamp_absorbs_the_penalties() -> None:
    event = make_event(confidence=0.0, ranking_hints=full_hints(0.0, duplication_ratio=1.0))
    assert exact_total(event) == Decimal("-0.15")
    assert importance(event) == 0.0


def test_penalties_are_bounded_at_fifteen_hundredths_combined() -> None:
    """RANKING.md §5: the maximum combined deduction is 0.15."""
    worst = make_event(confidence=0.0, ranking_hints=full_hints(0.5, duplication_ratio=1.0))
    best = make_event(confidence=1.0, ranking_hints=full_hints(0.5, duplication_ratio=0.0))
    assert exact_total(best) - exact_total(worst) == Decimal("0.15")


def test_penalty_coefficients_match_the_pinned_contract() -> None:
    assert CONFIDENCE_PENALTY_WEIGHT == Decimal("0.10")
    assert DUPLICATION_PENALTY_WEIGHT == Decimal("0.05")
    event = make_event(confidence=0.6, ranking_hints=full_hints(0.0, duplication_ratio=0.4))
    assert dict(penalty_terms(event)) == {
        "confidence_penalty": Decimal("-0.040"),
        "duplication_penalty": Decimal("-0.020"),
    }


def test_importance_carries_no_time_term(build_time: str) -> None:
    """ADR-0006: importance must not move because the clock did.

    Two events identical except for when they happened score identically. If this ever fails,
    every event is rewritten on every batch and the diff stops meaning anything.
    """
    early = make_event(first_seen="2026-01-02T00:00:00Z", last_updated="2026-01-02T03:00:00Z",
                       ranking_hints=full_hints(0.5))
    late = make_event(first_seen="2026-07-19T00:00:00Z", last_updated="2026-07-19T03:00:00Z",
                      ranking_hints=full_hints(0.5))
    assert importance(early) == importance(late)
    assert build_time not in repr(importance(late))


def test_importance_is_quantized_and_bounded() -> None:
    for confidence in (0.0, 0.33, 0.5, 0.917, 1.0):
        value = importance(make_event(confidence=confidence))
        assert 0.0 <= value <= 1.0
        assert round(value, 3) == value


def test_weighted_terms_cover_all_eleven_and_sum_with_penalties_to_the_exact_total() -> None:
    event = make_event(confidence=0.91, ranking_hints=full_hints(0.4, duplication_ratio=0.2))
    terms = weighted_terms(event) + penalty_terms(event)
    assert len(terms) == 13
    assert sum((v for _, v in terms), Decimal(0)) == exact_total(event)


def test_a_profile_reweights_the_same_features() -> None:
    """A science-heavy event outscores itself under ``science`` and undersells under ``politics``."""
    event = make_event(
        ranking_hints=full_hints(0.2, scientific_significance=1.0, novelty=1.0)
    )
    assert importance(event, "science") > importance(event, "global") > importance(event, "politics")


# --------------------------------------------------------------------------------------
# freshness
# --------------------------------------------------------------------------------------


def test_half_life_is_exactly_thirty_six_hours() -> None:
    """The single most load-bearing constant in the decay curve."""
    assert FRESHNESS_HALF_LIFE_HOURS == 36.0
    assert freshness("2026-07-18T07:00:00Z", "2026-07-19T19:00:00Z") == 0.5


@pytest.mark.parametrize(
    ("age", "expected"),
    [(0, 1.0), (6, 0.891), (12, 0.794), (18, 0.707), (36, 0.5), (72, 0.25), (144, 0.062)],
)
def test_published_decay_table(age: int, expected: float) -> None:
    """Reproduces RANKING.md §6 exactly. That table is a promise to consumers."""
    from gitnews.core import shift

    last_updated = shift(BUILD_TIME, hours=-age)
    assert freshness(last_updated, BUILD_TIME) == expected


def test_published_freshness_reaches_zero_but_rank_score_does_not() -> None:
    """RANKING.md §6 says freshness "should never reach zero, so an old but overwhelmingly
    important event does not vanish from the feed entirely".

    The published value *does* reach zero: quantization at three decimals floors anything under
    0.0005, which happens at roughly 395 hours (~16 days), and the float itself underflows to 0
    at about 4.4 years. What actually delivers the stated guarantee is the 0.6 floor in
    ``rank_score`` -- an infinitely stale event still keeps 60% of its importance, so it is
    outranked but never erased. Asserted here so the property is pinned to the mechanism that
    provides it rather than to the one the prose credits.
    """
    ancient = freshness("2020-01-01T00:00:00Z", BUILD_TIME)
    assert ancient == 0.0
    assert rank_score(0.95, ancient) == 0.57
    assert rank_score(0.95, ancient) > rank_score(0.5, 1.0)


def test_freshness_is_monotonically_non_increasing_in_age() -> None:
    from gitnews.core import shift

    values = [freshness(shift(BUILD_TIME, hours=-h), BUILD_TIME) for h in range(0, 240, 3)]
    assert values == sorted(values, reverse=True)


def test_a_future_last_updated_is_floored_rather_than_amplified() -> None:
    """Clock skew must not produce freshness above 1 or a negative printed exponent."""
    assert age_hours("2026-07-20T19:00:00Z", BUILD_TIME) == 0.0
    assert freshness("2026-07-20T19:00:00Z", BUILD_TIME) == 1.0


def test_freshness_requires_an_explicit_build_time() -> None:
    """There is no wall-clock default, and there must never be one (guide 16.2)."""
    from gitnews.core import InvalidTimestamp

    with pytest.raises(InvalidTimestamp):
        freshness("2026-07-19T15:00:00Z", "")


# --------------------------------------------------------------------------------------
# rank_score
# --------------------------------------------------------------------------------------


def test_multiplier_spans_exactly_point_six_to_one() -> None:
    assert rank_score(1.0, 0.0) == 0.6
    assert rank_score(1.0, 1.0) == 1.0
    assert rank_score(0.0, 1.0) == 0.0


def test_rank_score_is_monotone_non_decreasing_in_importance() -> None:
    for fresh in (0.0, 0.25, 0.5, 0.935, 1.0):
        values = [rank_score(i / 100, fresh) for i in range(101)]
        assert values == sorted(values), f"not monotone at freshness={fresh}"


def test_rank_score_is_monotone_non_decreasing_in_freshness() -> None:
    for imp in (0.0, 0.1, 0.483, 0.6, 1.0):
        values = [rank_score(imp, f / 100) for f in range(101)]
        assert values == sorted(values), f"not monotone at importance={imp}"


def test_freshness_can_suppress_by_at_most_forty_percent() -> None:
    """RANKING.md §7: a week-old 0.9 still outranks a brand-new 0.5.

    The exact operands are asserted, not just the inequality. Asserting only
    ``stale_major > fresh_minor`` is true across a wide band of wrong arithmetic, and it was:
    §7 published ``0.4 · 0.016 -> 0.546`` for a week-old event, but 0.016 is the freshness at
    215 hours, not 168. The inequality held at the wrong number, so nothing failed. A worked
    example in published methodology is a claim about the implementation, and it has to be
    checked as tightly as any other claim.
    """
    week_old = freshness("2026-07-12T19:00:00Z", BUILD_TIME)
    assert week_old == pytest.approx(0.039, abs=5e-4), "§6 half-life is 36h: 2^(-168/36)"

    stale_major = rank_score(0.9, week_old)
    fresh_minor = rank_score(0.5, 1.0)
    assert stale_major == pytest.approx(0.554, abs=5e-4), "the §7 worked example"
    assert stale_major > fresh_minor
    assert rank_score(0.9, 0.0) == pytest.approx(0.54)


def test_rank_score_is_reproducible_from_published_numbers() -> None:
    """RANKING.md §7 and §10, and the schema example, must all recompute exactly."""
    assert rank_score(0.6, 0.935) == 0.584
    assert rank_score(0.483, 0.993) == 0.482


def test_rank_score_is_quantized_and_bounded() -> None:
    for imp in (0.0, 0.137, 0.5, 0.999, 1.0):
        for fresh in (0.0, 0.062, 0.5, 1.0):
            value = rank_score(imp, fresh)
            assert 0.0 <= value <= 1.0
            assert round(value, 3) == value


# --------------------------------------------------------------------------------------
# rank_changed
# --------------------------------------------------------------------------------------


def test_threshold_is_exactly_one_hundredth() -> None:
    assert RANK_CHANGE_THRESHOLD == Decimal("0.01")


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        (0.60, 0.61, True),   # exactly at the threshold: fires
        (0.60, 0.609, False),
        (0.60, 0.59, True),   # symmetric: a drop is a change
        (0.60, 0.591, False),
        (0.60, 0.60, False),
        (0.0, 1.0, True),
        (0.999, 1.0, False),
    ],
)
def test_threshold_predicate(previous: float, current: float, expected: bool) -> None:
    assert rank_changed(previous, current) is expected


def test_threshold_is_decided_in_decimal_not_float() -> None:
    """Both of these differ by 0.01 decimally; in float one is above and one below.

    ``0.62 - 0.61 == 0.010000000000000009`` and ``0.71 - 0.70 == 0.009999999999999898``. A float
    comparison would fire for one and not the other, which is indefensible to a reader.
    """
    assert rank_changed(0.61, 0.62) is True
    assert rank_changed(0.70, 0.71) is True


def test_a_new_event_is_added_not_rank_changed() -> None:
    """No stored importance means no transition to report; double-counting inflates the manifest."""
    assert rank_changed(None, 0.9) is False


def test_threshold_is_above_the_quantization_step() -> None:
    """0.01 must be about materiality, not about third-decimal noise (RANKING.md §9)."""
    assert RANK_CHANGE_THRESHOLD > Decimal("0.001")
    assert rank_changed(0.500, 0.501) is False
