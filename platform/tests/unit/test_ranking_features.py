"""Feature extraction: range, determinism, hint precedence, and derivation direction.

The features are estimates, so these tests do not assert particular values for structurally
derived features -- that would freeze a judgement call into a regression test and make every
future retune look like a bug. They assert the properties the derivations are published as
having: bounded, deterministic, quantized, hint-dominated, and monotone in the structural signal
each one claims to read (RANKING.md §3).
"""

from __future__ import annotations

from typing import Any

import pytest

from gitnews.ranking import features
from gitnews.ranking.features import FEATURE_NAMES, duplication_ratio, extract

EVENT_ID = "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P"


def make_event(**overrides: Any) -> dict[str, Any]:
    """A minimal, structurally complete fixture event.

    Built inline rather than loaded from ``platform/fixtures/`` so this file has no dependency on
    a corpus another agent owns. Entities are from the pinned fictional world (BUILD_PLAN 2.10).
    """
    event: dict[str, Any] = {
        "id": EVENT_ID,
        "version": 1,
        "headline": "Valdenian Geological Institute reports seismic activity in the Kestrel Basin",
        "status": "developing",
        "confidence": 0.8,
        "first_seen": "2026-07-19T12:00:00Z",
        "last_updated": "2026-07-19T15:00:00Z",
        "topics": ["world"],
        "locations": ["XA"],
        "entities": [
            {"id": "org-vgi", "name": "Valdenian Geological Institute", "type": "organization"}
        ],
        "claims": [
            {"id": "clm_01K0A2Z6RMTH7N4J9W8G5A2M1P", "claim_type": "occurrence", "core": True}
        ],
        "sources": [
            {
                "id": "src_01K0A2Z6RMTH7N4J9W8G5A2M1P",
                "source_type": "official_primary",
                "independence_group": "valdenia-public-broadcasting",
                "reliability_tier": "A",
            }
        ],
    }
    event.update(overrides)
    return event


ALL_FEATURES = [getattr(features, name) for name in FEATURE_NAMES]


@pytest.mark.parametrize("name", FEATURE_NAMES)
def test_feature_is_bounded_for_every_shape_of_event(name: str) -> None:
    """Including degenerate events. Nothing downstream clamps these a second time."""
    extractor = getattr(features, name)
    shapes = [
        make_event(),
        make_event(topics=[], locations=[], entities=[], claims=[], sources=[]),
        make_event(topics=["business", "climate", "health", "politics", "science",
                           "security", "technology", "world"]),
        make_event(locations=["XA", "XB", "XC", "XA-01", "XB-14"], version=40),
        make_event(status="retracted", version=99, last_updated="2026-09-19T15:00:00Z"),
        # Inconsistent record: last_updated before first_seen. Must not produce a negative span
        # and thereby a feature above 1.
        make_event(first_seen="2026-07-19T18:00:00Z", last_updated="2026-07-19T12:00:00Z"),
        {"id": EVENT_ID},  # nothing but an id
    ]
    for event in shapes:
        value = extractor(event)
        assert 0.0 <= value <= 1.0, f"{name} out of range on {event.get('status')}"


@pytest.mark.parametrize("name", FEATURE_NAMES)
def test_feature_is_quantized_to_three_decimals(name: str) -> None:
    value = getattr(features, name)(make_event(locations=["XA", "XB"], version=3))
    assert round(value, 3) == value


@pytest.mark.parametrize("name", FEATURE_NAMES)
def test_feature_is_deterministic(name: str) -> None:
    """Same input, same output -- the byte-identical rebuild gate rests on this."""
    extractor = getattr(features, name)
    event = make_event(locations=["XB", "XA"], topics=["politics", "business"], version=4)
    assert len({extractor(event) for _ in range(5)}) == 1


@pytest.mark.parametrize("name", FEATURE_NAMES)
def test_explicit_hint_wins_over_structural_derivation(name: str) -> None:
    """A stored measurement always beats a structural guess (RANKING.md §3)."""
    event = make_event(ranking_hints={name: 0.777})
    assert getattr(features, name)(event) == 0.777


@pytest.mark.parametrize("name", FEATURE_NAMES)
def test_absent_hint_falls_through_rather_than_to_zero(name: str) -> None:
    """``ranking_hints`` is partial by design; a missing key is not a measured zero."""
    hinted = make_event(ranking_hints={"novelty": 0.5})
    bare = make_event()
    if name != "novelty":
        assert getattr(features, name)(hinted) == getattr(features, name)(bare)


def test_extract_returns_the_eleven_features_in_declared_order() -> None:
    vector = extract(make_event())
    assert list(vector) == list(FEATURE_NAMES)
    assert all(0.0 <= v <= 1.0 for v in vector.values())


# --------------------------------------------------------------------------------------
# Derivation direction: each feature must move with the signal its docstring claims
# --------------------------------------------------------------------------------------


def test_geographic_scope_rises_with_distinct_countries() -> None:
    one = features.geographic_scope(make_event(locations=["XA"]))
    two = features.geographic_scope(make_event(locations=["XA", "XB"]))
    three = features.geographic_scope(make_event(locations=["XA", "XB", "XC"]))
    assert 0 < one < two < three


def test_geographic_scope_is_zero_without_locations() -> None:
    assert features.geographic_scope(make_event(locations=[])) == 0.0


def test_geographic_scope_narrows_for_a_subnational_event() -> None:
    country = features.geographic_scope(make_event(locations=["XA"]))
    province = features.geographic_scope(make_event(locations=["XA-01"]))
    assert province < country


def test_affected_population_rises_with_population_facing_topics() -> None:
    science = features.affected_population(make_event(topics=["science"]))
    health = features.affected_population(make_event(topics=["health"]))
    assert health > science


def test_economic_consequence_rises_with_a_financial_claim() -> None:
    plain = make_event(topics=["business"])
    financial = make_event(
        topics=["business"],
        claims=[{"id": "clm_1", "claim_type": "financial_result", "core": True}],
    )
    assert features.economic_consequence(financial) > features.economic_consequence(plain)


def test_institutional_consequence_rises_with_a_legal_status_claim() -> None:
    plain = make_event(topics=["politics"])
    legal = make_event(
        topics=["politics"],
        claims=[{"id": "clm_1", "claim_type": "legal_status", "core": True}],
    )
    assert features.institutional_consequence(legal) > features.institutional_consequence(plain)


def test_policy_significance_needs_a_policy_claim_and_an_official_source() -> None:
    """The claim term dominates; the official-source term is a real but smaller lift."""
    reported = make_event(
        topics=["politics"],
        claims=[{"id": "clm_1", "claim_type": "policy_change", "core": True}],
        sources=[{"id": "src_1", "source_type": "secondary_reporting",
                  "independence_group": "continental-news-syndicate"}],
    )
    gazetted = make_event(
        topics=["politics"],
        claims=[{"id": "clm_1", "claim_type": "policy_change", "core": True}],
        sources=[{"id": "src_1", "source_type": "official_primary",
                  "independence_group": "meridian-ministry-of-trade"}],
    )
    unrelated = make_event(
        topics=["politics"],
        claims=[{"id": "clm_1", "claim_type": "date", "core": True}],
        sources=reported["sources"],
    )
    assert (
        features.policy_significance(gazetted)
        > features.policy_significance(reported)
        > features.policy_significance(unrelated)
    )


def test_scientific_significance_is_topic_dominated() -> None:
    science = features.scientific_significance(make_event(topics=["science"]))
    politics = features.scientific_significance(make_event(topics=["politics"]))
    assert science > politics + 0.3


def test_security_consequence_rises_with_topic_and_reach() -> None:
    narrow = features.security_consequence(make_event(topics=["security"], locations=["XA"]))
    wide = features.security_consequence(
        make_event(topics=["security"], locations=["XA", "XB", "XC"])
    )
    unrelated = features.security_consequence(make_event(topics=["science"], locations=["XA"]))
    assert wide > narrow > unrelated


def test_irreversibility_rises_as_an_event_settles() -> None:
    developing = features.irreversibility(make_event(status="developing"))
    resolved = features.irreversibility(make_event(status="resolved"))
    assert resolved > developing


def test_escalation_potential_is_highest_while_developing() -> None:
    order = [
        features.escalation_potential(make_event(status=s))
        for s in ("developing", "disputed", "signal", "confirmed", "resolved")
    ]
    assert order == sorted(order, reverse=True)
    assert features.escalation_potential(make_event(status="retracted")) < order[-1]


def test_novelty_falls_with_version_and_with_elapsed_span() -> None:
    fresh = make_event(version=1, last_updated="2026-07-19T12:00:00Z")
    revised = make_event(version=7, last_updated="2026-07-19T12:00:00Z")
    aged = make_event(version=1, last_updated="2026-07-25T12:00:00Z")
    assert features.novelty(fresh) > features.novelty(revised)
    assert features.novelty(fresh) > features.novelty(aged)


def test_persistence_rises_with_span_and_revisions() -> None:
    new = make_event(version=1, last_updated="2026-07-19T12:00:00Z")
    established = make_event(version=6, last_updated="2026-07-26T12:00:00Z")
    assert features.persistence(established) > features.persistence(new)


def test_novelty_and_persistence_move_oppositely_on_age() -> None:
    """They share inputs deliberately and must not have collapsed into one signal."""
    new = make_event(version=1, last_updated="2026-07-19T12:00:00Z")
    old = make_event(version=8, last_updated="2026-07-27T12:00:00Z")
    assert features.novelty(new) > features.novelty(old)
    assert features.persistence(new) < features.persistence(old)


def test_an_inconsistent_span_is_floored_not_negated() -> None:
    """``last_updated`` before ``first_seen`` must not inflate novelty above a new event."""
    backwards = make_event(first_seen="2026-07-19T18:00:00Z", last_updated="2026-07-19T12:00:00Z")
    instant = make_event(first_seen="2026-07-19T12:00:00Z", last_updated="2026-07-19T12:00:00Z")
    assert features.novelty(backwards) == features.novelty(instant)


def test_unknown_topic_contributes_nothing_rather_than_raising() -> None:
    """Enum conformance is the schema gate's job, not the ranking module's."""
    for name in FEATURE_NAMES:
        assert 0.0 <= getattr(features, name)(make_event(topics=["sports"])) <= 1.0


# --------------------------------------------------------------------------------------
# Duplication ratio
# --------------------------------------------------------------------------------------


def _source(index: int, group: str) -> dict[str, Any]:
    return {
        "id": f"src_01K0A2Z6RMTH7N4J9W8G5A2M{index}P",
        "source_type": "primary_reporting",
        "independence_group": group,
    }


def test_duplication_ratio_is_zero_for_fully_independent_sources() -> None:
    event = make_event(
        sources=[_source(1, "valdenia-public-broadcasting"), _source(2, "meridian-wire-service")]
    )
    assert duplication_ratio(event) == 0.0


def test_duplication_ratio_counts_collapsed_independence_groups() -> None:
    """Four documents, two groups -> half the set adds no corroboration."""
    event = make_event(
        sources=[
            _source(1, "meridian-wire-service"),
            _source(2, "meridian-wire-service"),
            _source(3, "openwire-aggregator"),
            _source(4, "openwire-aggregator"),
        ]
    )
    assert duplication_ratio(event) == 0.5


def test_duplication_ratio_is_zero_for_a_single_source() -> None:
    assert duplication_ratio(make_event(sources=[_source(1, "trade-signal-weekly")])) == 0.0
    assert duplication_ratio(make_event(sources=[])) == 0.0


def test_duplication_ratio_honours_a_measured_hint() -> None:
    """The published definition uses ``normalized_text_hash``, which lives in the private store.

    When the extractor measured it, the hint must win over the independence-group approximation.
    """
    event = make_event(
        sources=[_source(1, "meridian-wire-service"), _source(2, "meridian-wire-service")],
        ranking_hints={"duplication_ratio": 0.2},
    )
    assert duplication_ratio(event) == 0.2
