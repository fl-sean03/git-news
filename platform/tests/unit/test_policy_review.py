"""The nine human-review triggers: each firing alone, each staying silent, none approving."""

from __future__ import annotations

import pytest

from gitnews.core import encode_ulid, make_id
from gitnews.policy.confirmation import RULESET_VERSION, evaluate_claim
from gitnews.policy.contradiction import Contradiction
from gitnews.policy.independence import CONTRADICTS, SUPPORTS
from gitnews.policy.review import (
    HIGH_IMPORTANCE_THRESHOLD,
    RAPID_ESCALATION_HOURS,
    TRIGGER_CODES,
    requires_review,
    review_triggers,
)

FIXED_MS = 1_784_000_000_000
BUILD_TIME = "2026-07-19T19:00:00Z"

VPB = ("Valdenia Public Broadcasting", "A", "valdenia-public-broadcasting")
MWS = ("Meridian Wire Service", "A", "meridian-wire-service")
CHRONICLE = ("The Kestrel Chronicle", "B", "kestrel-chronicle")
TRADE_SIGNAL = ("Trade Signal Weekly", "C", "trade-signal-weekly")


def _ulid(seed: int) -> str:
    return encode_ulid(FIXED_MS, bytes([0] * 8 + [seed >> 8, seed & 0xFF]))


def sid(seed: int) -> str:
    return make_id("src", _ulid(seed))


def cid(seed: int) -> str:
    return make_id("clm", _ulid(seed))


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
        "publisher_id": make_id("pub", _ulid(300 + seed)),
        "publisher_name": name,
        "title": f"Synthetic bulletin {seed}",
        "url": f"https://vpb.example/story/{seed}",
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
    claim_type: str = "occurrence",
    seed: int = 1,
) -> dict[str, object]:
    evidence = [{"source_id": doc["id"], "stance": SUPPORTS} for doc in supporting]
    evidence += [{"source_id": doc["id"], "stance": CONTRADICTS} for doc in against]
    return {
        "id": cid(seed),
        "text": "A synthetic assertion about Aurelian Dynamics.",
        "claim_type": claim_type,
        "status": "proposed",
        "confidence": 0.5,
        "core": core,
        "evidence": evidence,
        "first_seen": "2026-07-19T17:10:00Z",
        "last_evaluated": "2026-07-19T17:10:00Z",
        "extractor_version": "v1",
        "ruleset_version": RULESET_VERSION,
        "human_reviewed": False,
    }


def event(**overrides: object) -> dict[str, object]:
    """A deliberately unremarkable event: importance below the bar, two independent groups,
    two hours old, developing, no person entity. It fires nothing."""
    docs = [source(1, VPB), source(2, CHRONICLE)]
    base: dict[str, object] = {
        "id": make_id("evt", _ulid(1)),
        "version": 3,
        "headline": "Calder Freight Group reschedules a Meridian route",
        "summary": "A synthetic event in the fixture world.",
        "status": "developing",
        "first_seen": "2026-07-19T17:00:00Z",
        "last_updated": "2026-07-19T18:30:00Z",
        "importance": 0.42,
        "confidence": 0.6,
        "topics": ["business"],
        "entities": [],
        "locations": ["XB"],
        "claims": [claim(*docs)],
        "sources": docs,
        "independent_source_count": 2,
        "schema_version": "0.1.0",
        "data_status": "fixture",
    }
    base.update(overrides)
    return base


def codes(**kwargs: object) -> tuple[str, ...]:
    subject = kwargs.pop("event", None) or event()
    return tuple(
        t.code
        for t in review_triggers(subject, build_time=BUILD_TIME, **kwargs)  # type: ignore[arg-type]
    )


# --- the list itself ------------------------------------------------------------------


def test_there_are_exactly_nine_triggers() -> None:
    assert len(TRIGGER_CODES) == 9
    assert TRIGGER_CODES == tuple(sorted(TRIGGER_CODES))
    assert len(set(TRIGGER_CODES)) == 9


def test_an_unremarkable_event_fires_nothing() -> None:
    """Nine independent axes; a record slips through only by being ordinary on all of them."""
    assert codes() == ()
    assert requires_review(event(), build_time=BUILD_TIME) is False


def test_nothing_in_this_module_approves() -> None:
    """Approval enters the system once, as `human_reviewed`, read only by rule R4."""
    import gitnews.policy.review as review

    exported = {name for name in review.__all__ if not name.isupper()}
    assert exported == {"ReviewTrigger", "requires_review", "review_triggers"}
    for name in dir(review):
        assert "approve" not in name.lower()


# --- each trigger, fired in isolation --------------------------------------------------


def test_sensitive_domain() -> None:
    assert codes(sensitive_domains=["conflict"]) == ("sensitive_domain",)


def test_sensitive_domain_detail_names_the_domains() -> None:
    triggers = review_triggers(
        event(), build_time=BUILD_TIME, sensitive_domains=["mass_casualty", "conflict"]
    )
    assert triggers[0].detail == "classified as conflict, mass_casualty"


def test_high_importance() -> None:
    assert codes(event=event(importance=0.91)) == ("high_importance",)


def test_high_importance_fires_exactly_at_the_threshold() -> None:
    assert codes(event=event(importance=HIGH_IMPORTANCE_THRESHOLD)) == ("high_importance",)
    assert codes(event=event(importance=HIGH_IMPORTANCE_THRESHOLD - 0.001)) == ()


def test_single_group_confirmation() -> None:
    """A confirmation resting on one independence group is a manufactured confirmation."""
    docs = [source(1, MWS), source(2, MWS, group="meridian-wire-service")]
    subject = event(
        status="confirmed",
        sources=docs,
        claims=[claim(*docs)],
        first_seen="2026-07-19T10:00:00Z",
    )
    assert codes(event=subject) == ("single_group_confirmation",)


def test_single_group_confirmation_ignores_the_authored_count() -> None:
    docs = [source(1, MWS), source(2, MWS, group="meridian-wire-service")]
    subject = event(
        status="confirmed",
        sources=docs,
        claims=[claim(*docs)],
        independent_source_count=9,  # authored, wrong
        first_seen="2026-07-19T10:00:00Z",
    )
    assert "single_group_confirmation" in codes(event=subject)


def test_single_group_confirmation_does_not_fire_below_confirmed() -> None:
    docs = [source(1, MWS), source(2, MWS, group="meridian-wire-service")]
    subject = event(status="developing", sources=docs, claims=[claim(*docs)])
    assert codes(event=subject) == ()


def test_direct_evidence_only() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    subject = claim(*docs)
    decision = evaluate_claim(subject, docs)
    assert decision.support.rule == "R3"
    assert codes(claim_decisions=[decision]) == ("direct_evidence_only",)


def test_direct_evidence_only_ignores_peripheral_claims() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    decision = evaluate_claim(claim(*docs, core=False), docs)
    assert decision.support.rule == "R3"
    assert codes(claim_decisions=[decision]) == ()


def test_direct_evidence_only_does_not_fire_for_other_rules() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate_claim(claim(*docs), docs)
    assert decision.support.rule == "R1"
    assert codes(claim_decisions=[decision]) == ()


def contradiction(severity: str, *, core: bool = True) -> Contradiction:
    return Contradiction(
        claim_id=cid(1),
        core=core,
        severity=severity,  # type: ignore[arg-type]
        reason="synthetic",
        rule=None,
        contradicting_source_ids=(sid(2),),
        contradicting_groups=("kestrel-chronicle",),
        supporting_source_ids=(sid(1),),
        supporting_groups=("valdenia-public-broadcasting",),
    )


@pytest.mark.parametrize("severity", ["material", "fundamental"])
def test_material_contradiction(severity: str) -> None:
    assert codes(contradictions=[contradiction(severity)]) == ("material_contradiction",)


def test_minor_contradiction_does_not_trigger_review() -> None:
    assert codes(contradictions=[contradiction("minor")]) == ()


def test_retraction_proposed_by_flag() -> None:
    assert codes(retraction_proposed=True) == ("retraction_proposed",)


@pytest.mark.parametrize("terminal", ["retracted", "dismissed"])
def test_terminal_status_proposal_triggers_review(terminal: str) -> None:
    """Terminal states are irreversible; nothing reaches one unreviewed (BUILD_PLAN 2.6)."""
    assert codes(proposed_status=terminal) == ("retraction_proposed",)


def test_correction_proposed() -> None:
    assert codes(correction_proposed=True) == ("correction_proposed",)


def test_rapid_escalation() -> None:
    subject = event(status="confirmed", first_seen="2026-07-19T18:50:00Z")
    fired = codes(event=subject)
    assert "rapid_escalation" in fired


def test_rapid_escalation_does_not_fire_on_a_slow_confirmation() -> None:
    subject = event(status="confirmed", first_seen="2026-07-19T10:00:00Z")
    assert "rapid_escalation" not in codes(event=subject)


def test_rapid_escalation_uses_the_supplied_build_time_not_the_clock() -> None:
    subject = event(status="confirmed", first_seen="2026-07-19T18:50:00Z")
    at_publication = tuple(
        t.code for t in review_triggers(subject, build_time="2026-07-19T19:00:00Z")
    )
    much_later = tuple(
        t.code for t in review_triggers(subject, build_time="2026-07-20T19:00:00Z")
    )
    assert "rapid_escalation" in at_publication
    assert "rapid_escalation" not in much_later


def test_rapid_escalation_boundary() -> None:
    # first_seen exactly RAPID_ESCALATION_HOURS before build_time: not "rapid".
    assert RAPID_ESCALATION_HOURS == 0.5
    subject = event(status="confirmed", first_seen="2026-07-19T18:30:00Z")
    assert "rapid_escalation" not in codes(event=subject)


def test_named_person_exposure() -> None:
    subject = event(
        entities=[{"id": "person_a", "name": "A. Synthetic", "type": "person"}],
        claims=[claim(source(1, VPB), claim_type="legal_status")],
    )
    assert codes(event=subject) == ("named_person_exposure",)


def test_named_person_exposure_needs_both_halves() -> None:
    person_only = event(
        entities=[{"id": "person_a", "name": "A. Synthetic", "type": "person"}]
    )
    claim_only = event(claims=[claim(source(1, VPB), claim_type="legal_status")])
    org_entity = event(
        entities=[{"id": "org_a", "name": "Aurelian Dynamics", "type": "organization"}],
        claims=[claim(source(1, VPB), claim_type="legal_status")],
    )
    assert codes(event=person_only) == ()
    assert codes(event=claim_only) == ()
    assert codes(event=org_entity) == ()


def test_named_person_exposure_ignores_peripheral_claims() -> None:
    subject = event(
        entities=[{"id": "person_a", "name": "A. Synthetic", "type": "person"}],
        claims=[claim(source(1, VPB), claim_type="legal_status", core=False)],
    )
    assert codes(event=subject) == ()


# --- composition ----------------------------------------------------------------------


def test_triggers_are_returned_sorted_by_code() -> None:
    fired = codes(
        event=event(importance=0.95),
        sensitive_domains=["conflict"],
        correction_proposed=True,
        contradictions=[contradiction("material")],
    )
    assert fired == tuple(sorted(fired))
    assert fired == (
        "correction_proposed",
        "high_importance",
        "material_contradiction",
        "sensitive_domain",
    )


def test_every_trigger_code_is_reachable() -> None:
    """Nothing in TRIGGER_CODES is documentation for a predicate that cannot fire."""
    # One independence group across both documents, so the confirmation rests on one party.
    docs = [source(1, MWS, group="wire"), source(2, CHRONICLE, group="wire")]
    subject = event(
        status="confirmed",
        importance=0.99,
        first_seen="2026-07-19T18:50:00Z",
        sources=docs,
        claims=[claim(*docs, claim_type="legal_status")],
        entities=[{"id": "person_a", "name": "A. Synthetic", "type": "person"}],
    )
    r3_docs = [source(3, TRADE_SIGNAL, "direct_evidence"), source(4, CHRONICLE)]
    fired = codes(
        event=subject,
        sensitive_domains=["elections"],
        contradictions=[contradiction("fundamental")],
        claim_decisions=[evaluate_claim(claim(*r3_docs), r3_docs)],
        correction_proposed=True,
        retraction_proposed=True,
    )
    assert set(fired) == set(TRIGGER_CODES)


def test_requires_review_agrees_with_the_trigger_list() -> None:
    assert requires_review(event(importance=0.99), build_time=BUILD_TIME) is True
    assert requires_review(event(), build_time=BUILD_TIME) is False


def test_every_trigger_carries_a_measured_detail() -> None:
    triggers = review_triggers(
        event(importance=0.95),
        build_time=BUILD_TIME,
        sensitive_domains=["conflict"],
        contradictions=[contradiction("material")],
    )
    for trigger in triggers:
        assert trigger.detail
        assert trigger.detail != trigger.code
