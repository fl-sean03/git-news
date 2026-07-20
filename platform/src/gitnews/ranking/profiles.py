"""Published weighting profiles: the global feed, plus one per topic.

Every profile reweights the *same* eleven features (BUILD_PLAN 2.8, RANKING.md §8). Never a
different feature set -- if ``science`` scored on features ``global`` did not have, a score would
not be comparable across profiles and "ranks first in science, fiftieth globally" would be a
statement about two incommensurable numbers rather than about two weightings of one number.

The global profile is pinned in BUILD_PLAN 2.8 and is not retunable here. The eight topic profiles
are pinned in ``docs/RANKING.md`` §8; that table and this module must agree exactly, and
``tests/unit/test_ranking_profiles.py`` asserts they do by parsing the published document.

Every profile sums to exactly 1.00, checked at import time (see :func:`_verify_profiles`). That
guarantee is load-bearing rather than cosmetic: it makes ``Σ(wᵢ·fᵢ)`` land in [0, 1] for any
feature vector in [0, 1], so the clamp in ``importance`` is a safety net instead of a silent
truncation that would compress the top of the feed.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Final

from gitnews.ranking.features import FEATURE_NAMES

__all__ = [
    "FEATURE_NAMES",
    "GLOBAL_PROFILE",
    "PROFILES",
    "PROFILE_NAMES",
    "UnknownProfile",
    "is_profile",
    "profile_for_topic",
    "weights_for",
]

#: The default profile, and the only one BUILD_PLAN pins numerically.
GLOBAL_PROFILE: Final = "global"


class UnknownProfile(KeyError):
    """Raised for a profile name outside the published ``RankingProfile`` enum.

    A ``KeyError`` subclass so the failure reads as what it is -- a lookup against a closed
    vocabulary -- while still being catchable by name at a publication gate.
    """


# Weight tables. Written as literal dicts in FEATURE_NAMES order rather than generated, because
# these eleven numbers per profile are the published ranking methodology: changing one is a
# governance act (README, "Governance"), and a generated table would hide that in a helper.
PROFILES: Final[Mapping[str, Mapping[str, float]]] = {
    # BUILD_PLAN 2.8, verbatim.
    "global": {
        "affected_population": 0.13,
        "economic_consequence": 0.12,
        "escalation_potential": 0.08,
        "geographic_scope": 0.09,
        "institutional_consequence": 0.12,
        "irreversibility": 0.08,
        "novelty": 0.06,
        "persistence": 0.05,
        "policy_significance": 0.10,
        "scientific_significance": 0.07,
        "security_consequence": 0.10,
    },
    # Lifts scientific_significance and economic_consequence together: a technology development
    # matters as capability and as market. Drops escalation_potential, the least diagnostic
    # feature within the topic -- almost no technology event escalates in the security sense.
    "technology": {
        "affected_population": 0.09,
        "economic_consequence": 0.16,
        "escalation_potential": 0.03,
        "geographic_scope": 0.05,
        "institutional_consequence": 0.10,
        "irreversibility": 0.07,
        "novelty": 0.12,
        "persistence": 0.05,
        "policy_significance": 0.10,
        "scientific_significance": 0.16,
        "security_consequence": 0.07,
    },
    # BUILD_PLAN 2.8: "science lifts scientific_significance and novelty". Both roughly triple
    # against global. Institutional and economic consequence fall, because a result's importance
    # is not a function of who published it or what it is worth.
    "science": {
        "affected_population": 0.10,
        "economic_consequence": 0.08,
        "escalation_potential": 0.05,
        "geographic_scope": 0.07,
        "institutional_consequence": 0.06,
        "irreversibility": 0.09,
        "novelty": 0.14,
        "persistence": 0.07,
        "policy_significance": 0.07,
        "scientific_significance": 0.22,
        "security_consequence": 0.05,
    },
    # BUILD_PLAN 2.8: "business lifts economic_consequence". It more than doubles to 0.26 and is
    # the heaviest single weight in any profile; the weight comes from security_consequence and
    # scientific_significance, which are rarely what makes a business development consequential.
    "business": {
        "affected_population": 0.10,
        "economic_consequence": 0.26,
        "escalation_potential": 0.04,
        "geographic_scope": 0.07,
        "institutional_consequence": 0.13,
        "irreversibility": 0.07,
        "novelty": 0.06,
        "persistence": 0.08,
        "policy_significance": 0.11,
        "scientific_significance": 0.05,
        "security_consequence": 0.03,
    },
    # Institutional consequence and policy significance carry the topic -- politics is the domain
    # where "who holds which power under which rule" is the fact. Novelty and scientific
    # significance drop to near zero: a novel political story is not thereby an important one.
    "politics": {
        "affected_population": 0.12,
        "economic_consequence": 0.08,
        "escalation_potential": 0.08,
        "geographic_scope": 0.09,
        "institutional_consequence": 0.20,
        "irreversibility": 0.09,
        "novelty": 0.02,
        "persistence": 0.05,
        "policy_significance": 0.19,
        "scientific_significance": 0.01,
        "security_consequence": 0.07,
    },
    # The breadth profile: affected_population and geographic_scope are lifted furthest, because
    # "world" exists to surface developments whose significance is how many people and places they
    # reach rather than what domain they belong to.
    "world": {
        "affected_population": 0.18,
        "economic_consequence": 0.07,
        "escalation_potential": 0.12,
        "geographic_scope": 0.15,
        "institutional_consequence": 0.09,
        "irreversibility": 0.10,
        "novelty": 0.02,
        "persistence": 0.04,
        "policy_significance": 0.07,
        "scientific_significance": 0.02,
        "security_consequence": 0.14,
    },
    # security_consequence and escalation_potential together take 0.40. This is the one profile
    # where what might happen next is weighted near what has already happened, because that is the
    # entire editorial purpose of a security feed.
    "security": {
        "affected_population": 0.13,
        "economic_consequence": 0.05,
        "escalation_potential": 0.16,
        "geographic_scope": 0.08,
        "institutional_consequence": 0.10,
        "irreversibility": 0.10,
        "novelty": 0.01,
        "persistence": 0.04,
        "policy_significance": 0.08,
        "scientific_significance": 0.01,
        "security_consequence": 0.24,
    },
    # affected_population takes 0.24, the heaviest weight this feature carries anywhere: a health
    # development's importance is very nearly the count of people it reaches. scientific
    # significance stays high because the underlying evidence is usually a study.
    "health": {
        "affected_population": 0.24,
        "economic_consequence": 0.05,
        "escalation_potential": 0.08,
        "geographic_scope": 0.09,
        "institutional_consequence": 0.07,
        "irreversibility": 0.11,
        "novelty": 0.04,
        "persistence": 0.06,
        "policy_significance": 0.10,
        "scientific_significance": 0.15,
        "security_consequence": 0.01,
    },
    # irreversibility takes 0.20 -- the heaviest it carries anywhere -- and persistence 0.14.
    # Climate is the domain where a change that cannot be undone and will still matter in a decade
    # is the definition of consequence, and where novelty is worth almost nothing.
    "climate": {
        "affected_population": 0.16,
        "economic_consequence": 0.07,
        "escalation_potential": 0.05,
        "geographic_scope": 0.12,
        "institutional_consequence": 0.04,
        "irreversibility": 0.20,
        "novelty": 0.01,
        "persistence": 0.14,
        "policy_significance": 0.10,
        "scientific_significance": 0.09,
        "security_consequence": 0.02,
    },
}

#: Sorted so that iteration order never depends on dict construction order.
PROFILE_NAMES: Final[tuple[str, ...]] = tuple(sorted(PROFILES))

_ONE: Final = Decimal("1.00")


def _verify_profiles() -> None:
    """Assert every profile is complete and sums to exactly 1.00, at import time.

    An explicit ``raise`` rather than the ``assert`` statement: ``assert`` is stripped under
    ``python -O``, and a weight table that silently stops summing to 1 in an optimized run would
    produce importance scores that are quietly compressed rather than obviously broken.

    Summed in ``Decimal``, not ``float``. ``0.13 + 0.12 + ... == 1.0`` is not reliably true in
    IEEE-754, and a check that has to be written with a tolerance is not a check that the weights
    were authored correctly -- it is a check that they were authored nearly correctly.
    """
    expected = frozenset(FEATURE_NAMES)
    for name in sorted(PROFILES):
        weights = PROFILES[name]
        present = frozenset(weights)
        if present != expected:
            missing = sorted(expected - present)
            extra = sorted(present - expected)
            raise ValueError(
                f"ranking profile {name!r} does not cover the eleven features: "
                f"missing={missing} unexpected={extra}"
            )
        total = sum((Decimal(str(weights[f])) for f in FEATURE_NAMES), Decimal(0))
        if total != _ONE:
            raise ValueError(
                f"ranking profile {name!r} weights sum to {total}, not 1.00. "
                "Profile weights are the published methodology; they must be exact."
            )


_verify_profiles()


def is_profile(name: str) -> bool:
    """True when ``name`` is a published profile."""
    return name in PROFILES


def weights_for(profile: str = GLOBAL_PROFILE) -> dict[str, float]:
    """The weight table for ``profile``, as a fresh dict in :data:`FEATURE_NAMES` order.

    A copy rather than the module constant, because this value is written directly into a ranking
    artifact's ``weights`` field. Handing out the shared mapping would let one careless mutation
    downstream rewrite the published methodology for every subsequent build in the process.
    """
    try:
        weights = PROFILES[profile]
    except KeyError:
        raise UnknownProfile(
            f"{profile!r} is not a published ranking profile; expected one of "
            f"{', '.join(PROFILE_NAMES)}"
        ) from None
    return {name: weights[name] for name in FEATURE_NAMES}


def profile_for_topic(topic: str) -> str:
    """The profile that ranks ``topic``, falling back to ``global``.

    Every member of the ``Topic`` enum has a profile of the same name, so the fallback fires only
    for a topic outside the closed vocabulary. Falling back rather than raising keeps an
    off-contract tag out of the publisher's error path: the event still gets ranked globally, and
    the schema gate is the thing that rejects the bad tag.
    """
    return topic if topic in PROFILES and topic != GLOBAL_PROFILE else GLOBAL_PROFILE
