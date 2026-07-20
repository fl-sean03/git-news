"""Importance ranking: eleven interpretable features, nine weighting profiles, three formulas.

The public surface of guide §14 and BUILD_PLAN 2.8. Split four ways because the four pieces have
genuinely different reasons to change: ``features`` is extraction, ``profiles`` is published
methodology under governance, ``score`` is the frozen arithmetic, and ``explain`` and ``rank`` are
presentation.

Engagement metrics are not inputs anywhere in this package, and there is no path by which they
could become one -- the pipeline does not collect them (guide §14.1, RANKING.md §1).
"""

from __future__ import annotations

from gitnews.ranking.explain import (
    COMPONENT_NAMES,
    Contribution,
    Explanation,
    explain,
    render_tree,
)
from gitnews.ranking.features import FEATURE_NAMES, duplication_ratio, extract
from gitnews.ranking.profiles import (
    GLOBAL_PROFILE,
    PROFILE_NAMES,
    PROFILES,
    UnknownProfile,
    is_profile,
    profile_for_topic,
    weights_for,
)
from gitnews.ranking.rank import (
    RANKING_FILES,
    build_all_rankings,
    build_ranking,
    event_path,
    rank_events,
    ranking_path,
    select_for_profile,
)
from gitnews.ranking.score import (
    CONFIDENCE_PENALTY_WEIGHT,
    DUPLICATION_PENALTY_WEIGHT,
    FRESHNESS_HALF_LIFE_HOURS,
    RANK_CHANGE_THRESHOLD,
    age_hours,
    feature_vector,
    freshness,
    importance,
    penalty_terms,
    rank_changed,
    rank_score,
    weighted_terms,
)

__all__ = [
    "COMPONENT_NAMES",
    "CONFIDENCE_PENALTY_WEIGHT",
    "Contribution",
    "DUPLICATION_PENALTY_WEIGHT",
    "Explanation",
    "FEATURE_NAMES",
    "FRESHNESS_HALF_LIFE_HOURS",
    "GLOBAL_PROFILE",
    "PROFILES",
    "PROFILE_NAMES",
    "RANKING_FILES",
    "RANK_CHANGE_THRESHOLD",
    "UnknownProfile",
    "age_hours",
    "build_all_rankings",
    "build_ranking",
    "duplication_ratio",
    "event_path",
    "explain",
    "extract",
    "feature_vector",
    "freshness",
    "importance",
    "is_profile",
    "penalty_terms",
    "profile_for_topic",
    "rank_changed",
    "rank_events",
    "rank_score",
    "ranking_path",
    "render_tree",
    "select_for_profile",
    "weighted_terms",
    "weights_for",
]
