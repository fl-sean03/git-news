"""The three ranking formulas, and the rank-change threshold.

BUILD_PLAN 2.8, frozen:

.. code-block:: text

    importance = clamp(Σ(wᵢ·fᵢ) − 0.10·(1 − confidence) − 0.05·duplication_ratio, 0, 1)
    freshness  = 2^(−age_hours / 36)
    rank_score = clamp(importance · (0.6 + 0.4·freshness), 0, 1)

Only the first belongs on an event. ``importance`` contains no time term at all -- every input to
it is either a structural property of the record or a difference between two timestamps the record
already carries -- so two builds from one store produce one number, and an event is rewritten only
when the world changed rather than when the clock moved. ``freshness`` and ``rank_score`` decay,
and are computed here but published only into ``rankings/*.json`` (ADR-0006).

**Where the arithmetic happens.** Weighted terms and penalties are accumulated in ``Decimal`` and
quantized exactly once, at the clamp. That is not fastidiousness: ``Σ(wᵢ·fᵢ)`` over eleven terms
accumulates enough IEEE-754 error to flip a third decimal, and a third decimal that flips between
runs rewrites an event file for no reason. Quantizing each term first and summing the rounded
values would be worse still -- eleven roundings of ±0.0005 can drift the total by 0.005, half the
0.01 rank-change threshold. Compare RANKING.md §10: the worked example's exact sum is 0.5997,
published as 0.6, where summing its own published contributions gives 0.601.

``rank_score``, by contrast, is deliberately computed from the **published, quantized** importance
and freshness, so a consumer recomputing it from the two numbers printed in a ranking file gets
exactly the third number printed beside them (RANKING.md §7, DATA_MODEL §19).
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Final

from gitnews.core import RANK_CHANGE_THRESHOLD, clamp, hours_between, score
from gitnews.ranking.features import FEATURE_NAMES, duplication_ratio, extract
from gitnews.ranking.profiles import GLOBAL_PROFILE, weights_for

__all__ = [
    "CONFIDENCE_PENALTY_WEIGHT",
    "DUPLICATION_PENALTY_WEIGHT",
    "FRESHNESS_HALF_LIFE_HOURS",
    "PENALTY_NAMES",
    "RANK_CHANGE_THRESHOLD",
    "RANK_FRESHNESS_FLOOR",
    "RANK_FRESHNESS_SPAN",
    "age_hours",
    "exact_total",
    "feature_vector",
    "freshness",
    "importance",
    "penalty_terms",
    "rank_changed",
    "rank_score",
    "weighted_terms",
]

Event = Mapping[str, Any]

#: Hours at which freshness halves. A full news cycle before a story loses half its recency
#: weight (RANKING.md §6).
FRESHNESS_HALF_LIFE_HOURS: Final = 36.0

#: ``0.10 · (1 − confidence)``. Bounded and small on purpose: a penalty large enough to reorder
#: the feed would turn "we are not yet sure" into "this does not matter" (RANKING.md §5).
CONFIDENCE_PENALTY_WEIGHT: Final = Decimal("0.10")

#: ``0.05 · duplication_ratio``. Removes part of the inflation twenty syndicated copies create.
DUPLICATION_PENALTY_WEIGHT: Final = Decimal("0.05")

#: Floor and span of the freshness multiplier: ``0.6 + 0.4·freshness`` ranges over [0.6, 1.0].
#: Freshness can suppress a stale event by at most 40% and can never promote an unimportant one.
RANK_FRESHNESS_FLOOR: Final = Decimal("0.6")
RANK_FRESHNESS_SPAN: Final = Decimal("0.4")

#: Re-exported from :mod:`gitnews.core` so ``gitnews.ranking.RANK_CHANGE_THRESHOLD`` keeps
#: resolving. Defined there rather than here because the publisher needs the same number and may
#: not import ranking; it was previously copied into ``publisher/manifest.py`` and nothing
#: asserted the two copies agreed.

#: The two negative rows of a components breakdown, in published order.
PENALTY_NAMES: Final[tuple[str, ...]] = ("confidence_penalty", "duplication_penalty")

_ONE: Final = Decimal(1)


def _exact(value: float) -> Decimal:
    """Lift a published (already quantized) score into exact decimal arithmetic.

    Via ``str`` rather than ``Decimal(float)``: ``Decimal(0.12)`` is
    ``0.11999999999999999555910790149937383830547332763671875``, which is the binary value and not
    the published one. The whole point is to compute on the numbers a consumer can read.
    """
    return Decimal(str(value))


def feature_vector(event: Event) -> dict[str, float]:
    """The eleven features for ``event``, quantized to the published precision."""
    return extract(event)


def weighted_terms(
    event: Event, profile: str = GLOBAL_PROFILE
) -> list[tuple[str, Decimal]]:
    """``(feature, wᵢ·fᵢ)`` for all eleven features, exact, in published feature order.

    Exposed rather than folded into :func:`importance` because ``explain`` renders exactly these
    products and a ranking entry publishes them as ``components``. One computation, three
    consumers -- a second implementation of the same sum is a second thing that can disagree with
    the published importance.
    """
    weights = weights_for(profile)
    vector = feature_vector(event)
    return [
        (name, _exact(vector[name]) * _exact(weights[name])) for name in FEATURE_NAMES
    ]


def penalty_terms(event: Event) -> list[tuple[str, Decimal]]:
    """``(name, −penalty)`` for both penalties, exact, in :data:`PENALTY_NAMES` order.

    Returned already negated so a breakdown is a flat list of signed contributions that sums to
    importance, rather than a list of positives plus a subtraction step a consumer has to know
    about. This is why a ranking entry's ``components`` is typed ``Contribution`` (−1..1) and not
    ``Score`` (0..1).
    """
    confidence = _exact(clamp(float(event.get("confidence", 0.0))))
    duplication = _exact(duplication_ratio(event))
    return [
        ("confidence_penalty", -(CONFIDENCE_PENALTY_WEIGHT * (_ONE - confidence))),
        ("duplication_penalty", -(DUPLICATION_PENALTY_WEIGHT * duplication)),
    ]


def exact_total(event: Event, profile: str = GLOBAL_PROFILE) -> Decimal:
    """The unclamped, unquantized sum of every weighted term and penalty.

    The value ``importance`` is the clamp of. Published separately so a test can assert that a
    rendered breakdown reconstructs the pre-quantization number rather than one that merely rounds
    to the same place.
    """
    terms = weighted_terms(event, profile) + penalty_terms(event)
    return sum((value for _, value in terms), Decimal(0))


def importance(event: Event, profile: str = GLOBAL_PROFILE) -> float:
    """``clamp(Σ(wᵢ·fᵢ) − penalties, 0, 1)`` -- the event's time-INDEPENDENT consequence score.

    Nothing here reads a clock. ``build_time`` is not a parameter and must never become one: the
    moment importance depends on when it was computed, every event is rewritten on every batch and
    the diff -- which is the product -- stops carrying information (ADR-0006).
    """
    return clamp(exact_total(event, profile))


def age_hours(last_updated: str, build_time: str) -> float:
    """Hours from an event's ``last_updated`` to the build time. Never negative.

    Clock skew or a source timestamped slightly ahead of the build would otherwise produce a
    negative age and a freshness above 1, which the clamp would flatten to 1 anyway -- but
    flooring here means the ``2^(-age/36)`` published in an explain tree matches the freshness
    printed beside it instead of showing a negative exponent.
    """
    return max(0.0, hours_between(last_updated, build_time))


def freshness(last_updated: str, build_time: str) -> float:
    """``2^(−age_hours / 36)`` -- time decay, for ranking artifacts only.

    Exponential rather than a step or a linear ramp for two reasons: it is continuous, so a small
    change in age never produces a discontinuous jump in ordering, and it never reaches zero, so
    an old but overwhelming event does not vanish from the feed (RANKING.md §6).

    ``build_time`` is an explicit argument. That is the whole mechanism by which a decaying value
    stays compatible with a byte-identical rebuild (guide §16.2): the decay is real, but the clock
    it decays against is an input to the build, not a call to ``datetime.now()``.
    """
    return clamp(2.0 ** (-age_hours(last_updated, build_time) / FRESHNESS_HALF_LIFE_HOURS))


def rank_score(importance_value: float, freshness_value: float) -> float:
    """``clamp(importance · (0.6 + 0.4·freshness), 0, 1)`` -- position in a ranked view.

    Takes the two published numbers rather than an event, because that is exactly what a consumer
    holds when they recompute it from a ranking file, and computing it any other way would let the
    published value drift from the reproducible one.

    Monotone non-decreasing in both arguments: the multiplier is positive for every freshness in
    [0, 1], so a more important event never ranks below a less important one of the same age, and
    a fresher event never ranks below a staler one of the same importance.
    """
    multiplier = RANK_FRESHNESS_FLOOR + RANK_FRESHNESS_SPAN * _exact(freshness_value)
    return clamp(_exact(importance_value) * multiplier)


def rank_changed(previous: float | None, current: float) -> bool:
    """Whether stored ``importance`` moved enough to rewrite the event (``≥ 0.01``).

    The predicate the publisher calls before emitting a ``rank_changed`` entry. Without a floor,
    ordinary feature drift rewrites most events on most builds and every diff is dominated by
    third-decimal movement, at which point ``git diff`` stops being a usable summary of what
    changed in the world (RANKING.md §9).

    ``previous is None`` returns False. An event with no stored importance is ``added``, and a
    change type describes a transition from a prior state -- reporting the first publication as
    both ``added`` and ``rank_changed`` would double-count it in the manifest.

    Compared in ``Decimal`` because the boundary case is the point: ``0.62 - 0.61`` is
    ``0.010000000000000009`` in float and ``0.71 - 0.70`` is ``0.009999999999999898``, so a float
    comparison against 0.01 would accept one and reject the other for no reason a reader could
    defend.
    """
    if previous is None:
        return False
    return abs(_exact(current) - _exact(previous)) >= RANK_CHANGE_THRESHOLD


def quantize(value: float) -> float:
    """Quantize to the published 3-decimal precision. Re-exported for callers of this module."""
    return score(value)
