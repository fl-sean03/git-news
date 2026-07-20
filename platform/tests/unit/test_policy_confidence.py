"""Confidence arithmetic: the pinned event formula, and the claim model built on it.

The event formula is fixed by BUILD_PLAN 2.7 and is tested against hand-computed values, not
against a re-implementation of itself -- a test that recomputes the formula it is testing
proves only that Python is deterministic.
"""

from __future__ import annotations

import pytest

from gitnews.core import encode_ulid, make_id, score
from gitnews.policy.confidence import (
    BASE_CONFIDENCE,
    CONTRADICTION_PENALTY,
    CORROBORATION_STEP,
    EVENT_MEAN_WEIGHT,
    EVENT_MIN_WEIGHT,
    MAX_CORROBORATION_BONUS,
    claim_confidence,
    claim_confidence_breakdown,
    event_confidence,
    event_confidence_from_claims,
)
from gitnews.policy.confirmation import RULESET_VERSION
from gitnews.policy.independence import CONTRADICTS, SUPPORTS

FIXED_MS = 1_784_000_000_000

VPB = ("Valdenia Public Broadcasting", "A", "valdenia-public-broadcasting")
MWS = ("Meridian Wire Service", "A", "meridian-wire-service")
CHRONICLE = ("The Kestrel Chronicle", "B", "kestrel-chronicle")
SYNDICATE = ("Continental News Syndicate", "B", "continental-news-syndicate")
TRADE_SIGNAL = ("Trade Signal Weekly", "C", "trade-signal-weekly")
OPENWIRE = ("Openwire Aggregator", "D", "openwire-aggregator")


def _ulid(seed: int) -> str:
    return encode_ulid(FIXED_MS, bytes([0] * 8 + [seed >> 8, seed & 0xFF]))


def sid(seed: int) -> str:
    return make_id("src", _ulid(seed))


def source(
    seed: int,
    publisher: tuple[str, str, str],
    source_type: str = "primary_reporting",
    *,
    group: str | None = None,
) -> dict[str, object]:
    name, tier, default_group = publisher
    return {
        "id": sid(seed),
        "publisher_id": make_id("pub", _ulid(700 + seed)),
        "publisher_name": name,
        "title": f"Synthetic bulletin {seed}",
        "url": f"https://kestrel.example/report/{seed}",
        "published_at": "2026-07-19T17:00:00Z",
        "retrieved_at": "2026-07-19T17:05:00Z",
        "source_type": source_type,
        "independence_group": group or default_group,
        "reliability_tier": tier,
        "language": "en",
        "content_hash": "sha256:" + f"{seed:064x}",
    }


def claim(
    *supporting: dict[str, object],
    against: tuple[dict[str, object], ...] = (),
    core: bool = True,
    status: str = "proposed",
    seed: int = 1,
) -> dict[str, object]:
    evidence = [{"source_id": doc["id"], "stance": SUPPORTS} for doc in supporting]
    evidence += [{"source_id": doc["id"], "stance": CONTRADICTS} for doc in against]
    return {
        "id": make_id("clm", _ulid(seed)),
        "text": "A synthetic assertion about Meridia.",
        "claim_type": "occurrence",
        "status": status,
        "confidence": 0.5,
        "core": core,
        "evidence": evidence,
        "first_seen": "2026-07-19T17:10:00Z",
        "last_evaluated": "2026-07-19T17:10:00Z",
        "extractor_version": "v1",
        "ruleset_version": RULESET_VERSION,
        "human_reviewed": False,
    }


def core_claim(confidence: float, *, core: bool = True, seed: int = 1) -> dict[str, object]:
    return {"id": make_id("clm", _ulid(seed)), "core": core, "confidence": confidence}


# --- the pinned event formula ---------------------------------------------------------


def test_weights_match_the_pinned_contract() -> None:
    assert (EVENT_MEAN_WEIGHT, EVENT_MIN_WEIGHT) == (0.7, 0.3)


def test_no_core_claims_is_zero() -> None:
    assert event_confidence([]) == 0.0
    assert event_confidence_from_claims([]) == 0.0
    assert event_confidence_from_claims([core_claim(0.99, core=False)]) == 0.0


def test_single_core_claim_is_its_own_confidence() -> None:
    # 0.7*0.8 + 0.3*0.8 = 0.8
    assert event_confidence([0.8]) == 0.8


def test_hand_computed_mixture() -> None:
    # mean(0.9, 0.6) = 0.75 -> 0.7*0.75 + 0.3*0.6 = 0.525 + 0.18 = 0.705
    assert event_confidence([0.9, 0.6]) == 0.705


def test_one_weak_core_claim_stays_visible() -> None:
    """The reason the minimum is weighted at all (dev guide §2.5, §12.4)."""
    strong_only = event_confidence([0.95, 0.95, 0.95, 0.95])
    with_a_weak_one = event_confidence([0.95, 0.95, 0.95, 0.20])

    plain_mean = (0.95 + 0.95 + 0.95 + 0.20) / 4  # 0.7625
    assert strong_only == 0.95
    assert with_a_weak_one == score(0.7 * plain_mean + 0.3 * 0.20)
    # The weighted minimum drags the published number well below the plain mean.
    assert with_a_weak_one < plain_mean - 0.15


def test_minimum_dominates_when_the_spread_is_wide() -> None:
    assert event_confidence([1.0, 1.0, 0.0]) < event_confidence([0.7, 0.7, 0.6])


def test_result_is_quantized_to_three_places() -> None:
    value = event_confidence([0.3333333, 0.6666667, 0.9999999])
    assert value == round(value, 3)
    assert len(str(value).split(".")[1]) <= 3


def test_order_of_claims_does_not_change_the_result() -> None:
    """A published score that moves with iteration order breaks byte-identical rebuild."""
    values = [0.11, 0.37, 0.52, 0.83, 0.29, 0.64, 0.05]
    assert event_confidence(values) == event_confidence(list(reversed(values)))
    assert event_confidence(values) == event_confidence(sorted(values))


def test_only_core_claims_count() -> None:
    claims = [
        core_claim(0.9, seed=1),
        core_claim(0.9, seed=2),
        core_claim(0.1, core=False, seed=3),
    ]
    assert event_confidence_from_claims(claims) == 0.9


def test_bounds() -> None:
    assert event_confidence([0.0, 0.0]) == 0.0
    assert event_confidence([1.0, 1.0]) == 1.0


# --- claim confidence -----------------------------------------------------------------


def test_verified_claim_starts_at_the_verified_base() -> None:
    docs = [source(1, VPB, "official_primary")]
    breakdown = claim_confidence_breakdown(claim(*docs), docs)
    assert breakdown.status == "verified"
    assert breakdown.base == BASE_CONFIDENCE["verified"]
    assert breakdown.corroboration_bonus == 0.0
    assert breakdown.value == 0.9


def test_statuses_are_ordered_by_confidence() -> None:
    """Evidence-quality adjustment must never let one status outscore a stronger one."""
    ordered = ["retracted", "refuted", "proposed", "disputed", "corroborated", "verified"]
    values = [BASE_CONFIDENCE[s] for s in ordered]
    assert values == sorted(values)
    # The widest adjustment cannot close the narrowest gap between adjacent bands.
    gaps = [b - a for a, b in zip(values, values[1:], strict=False)]
    assert MAX_CORROBORATION_BONUS < min(gaps)


def test_additional_independence_groups_add_a_bounded_bonus() -> None:
    two = [source(1, VPB), source(2, CHRONICLE)]
    three = [*two, source(3, MWS)]

    assert claim_confidence(claim(*two), two) == score(
        BASE_CONFIDENCE["verified"] + CORROBORATION_STEP
    )
    assert claim_confidence(claim(*three), three) == score(
        BASE_CONFIDENCE["verified"] + 2 * CORROBORATION_STEP
    )


def test_the_corroboration_bonus_is_capped() -> None:
    many = [
        source(1, VPB),
        source(2, CHRONICLE),
        source(3, MWS),
        source(4, SYNDICATE, group="g4"),
        source(5, SYNDICATE, group="g5"),
        source(6, SYNDICATE, group="g6"),
        source(7, SYNDICATE, group="g7"),
    ]
    breakdown = claim_confidence_breakdown(claim(*many), many)
    assert len(breakdown.independence_groups) == 7
    assert breakdown.corroboration_bonus == MAX_CORROBORATION_BONUS


def test_syndicated_copies_earn_no_corroboration_bonus() -> None:
    """Ten mastheads carrying one wire report are one group, so there is no bonus."""
    docs = [
        source(seed, MWS, group="meridian-wire-service") for seed in range(1, 11)
    ]
    breakdown = claim_confidence_breakdown(claim(*docs), docs)
    assert breakdown.independence_groups == ("meridian-wire-service",)
    assert breakdown.corroboration_bonus == 0.0


def test_a_minor_contradiction_shows_up_only_in_the_number() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, OPENWIRE)]
    docs = supporting + against
    breakdown = claim_confidence_breakdown(claim(*supporting, against=tuple(against)), docs)
    assert breakdown.status == "verified"
    assert breakdown.severity == "minor"
    assert breakdown.contradiction_penalty == CONTRADICTION_PENALTY["minor"]
    assert breakdown.value == score(BASE_CONFIDENCE["verified"] - CONTRADICTION_PENALTY["minor"])


def test_severity_separates_two_claims_that_both_read_disputed() -> None:
    material_docs = [source(1, VPB, "official_primary"), source(2, CHRONICLE)]
    material = claim(material_docs[0], against=(material_docs[1],))

    fundamental_docs = [source(3, VPB, "official_primary"), source(4, MWS, "official_primary")]
    fundamental = claim(fundamental_docs[0], against=(fundamental_docs[1],))

    soft = claim_confidence_breakdown(material, material_docs)
    hard = claim_confidence_breakdown(fundamental, fundamental_docs)

    assert soft.status == hard.status == "disputed"
    assert hard.value < soft.value


def test_unevaluated_claim_sits_at_the_proposed_base() -> None:
    docs = [source(1, OPENWIRE)]
    assert claim_confidence(claim(*docs), docs) == BASE_CONFIDENCE["proposed"]


def test_retracted_claim_is_zero() -> None:
    docs = [source(1, VPB, "official_primary")]
    assert claim_confidence(claim(*docs, status="retracted"), docs) == 0.0


def test_confidence_never_leaves_the_unit_interval() -> None:
    docs = [source(1, OPENWIRE), source(2, VPB, "official_primary")]
    contested = claim(docs[0], against=(docs[1],))
    value = claim_confidence(contested, docs)
    assert 0.0 <= value <= 1.0


def test_sensitive_domain_lowers_confidence_by_lowering_status() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    subject = claim(*docs)
    assert claim_confidence(subject, docs) > claim_confidence(
        subject, docs, domains=["conflict"]
    )


def test_breakdown_terms_reproduce_the_value() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE), source(3, OPENWIRE)]
    subject = claim(docs[0], docs[1], against=(docs[2],))
    breakdown = claim_confidence_breakdown(subject, docs)
    assert breakdown.value == score(
        breakdown.base + breakdown.corroboration_bonus - breakdown.contradiction_penalty
    )
    assert breakdown.reason


def test_claim_and_event_confidence_compose() -> None:
    docs = [source(1, VPB, "official_primary"), source(2, CHRONICLE)]
    strong = claim(*docs, seed=1)
    weak = claim(source(3, OPENWIRE), seed=2)
    weak_docs = [source(3, OPENWIRE)]

    claims = [
        {**strong, "confidence": claim_confidence(strong, docs), "core": True},
        {**weak, "confidence": claim_confidence(weak, weak_docs), "core": True},
    ]
    combined = event_confidence_from_claims(claims)
    assert 0.0 < combined < 0.9
    assert combined == event_confidence([c["confidence"] for c in claims])


@pytest.mark.parametrize("status", sorted(BASE_CONFIDENCE))
def test_every_claim_status_has_a_base(status: str) -> None:
    assert 0.0 <= BASE_CONFIDENCE[status] <= 1.0
