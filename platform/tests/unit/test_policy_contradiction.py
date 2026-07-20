"""Contradiction severity, the forced move to `disputed`, and the never-average invariant.

The invariant test at the bottom of this file is the one that matters most. Everything else
here grades disagreements; that one asserts the ledger never resolves a disagreement by
inventing a number nobody said (dev guide §12.4).
"""

from __future__ import annotations

import copy

import pytest

from gitnews.core import encode_ulid, make_id
from gitnews.policy.confirmation import RULESET_VERSION, evaluate_claim
from gitnews.policy.contradiction import (
    DISPUTING_SEVERITIES,
    SEVERITIES,
    SEVERITY_ORDER,
    classify,
    contradiction_report,
    forces_dispute,
    max_severity,
    resolve_claim,
)
from gitnews.policy.independence import CONTRADICTS, SUPPORTS
from gitnews.policy.status import derive_status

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
        "publisher_id": make_id("pub", _ulid(500 + seed)),
        "publisher_name": name,
        "title": f"Synthetic bulletin {seed}",
        "url": f"https://mws.example/wire/{seed}",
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
    text: str = "A synthetic assertion about Valdenia.",
    claim_type: str = "occurrence",
    seed: int = 1,
) -> dict[str, object]:
    evidence = [{"source_id": doc["id"], "stance": SUPPORTS} for doc in supporting]
    evidence += [{"source_id": doc["id"], "stance": CONTRADICTS} for doc in against]
    return {
        "id": cid(seed),
        "text": text,
        "claim_type": claim_type,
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


def event(claims: list[dict[str, object]], sources: list[dict[str, object]]) -> dict[str, object]:
    return {
        "id": make_id("evt", _ulid(1)),
        "version": 1,
        "headline": "Kestrel Port Authority reports a berth closure",
        "summary": "A synthetic event in the fixture world.",
        "status": "developing",
        "first_seen": "2026-07-19T17:00:00Z",
        "last_updated": "2026-07-19T17:30:00Z",
        "importance": 0.4,
        "confidence": 0.5,
        "topics": ["world"],
        "entities": [],
        "locations": ["XC"],
        "claims": claims,
        "sources": sources,
        "independent_source_count": 0,
        "schema_version": "0.1.0",
        "data_status": "fixture",
    }


# --- severity bands -------------------------------------------------------------------


def test_no_contradicting_evidence_yields_no_record() -> None:
    docs = [source(1, VPB, "official_primary")]
    assert classify(claim(*docs), docs) is None


def test_contradiction_satisfying_a_rule_is_fundamental() -> None:
    supporting = [source(1, VPB)]
    against = [source(2, MWS, "official_primary")]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.severity == "fundamental"
    assert found.rule == "R1"


def test_independent_tier_b_dissent_is_material() -> None:
    supporting = [source(1, VPB)]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.severity == "material"
    assert found.rule is None
    assert found.contradicting_groups == ("kestrel-chronicle",)


def test_low_tier_dissent_is_minor() -> None:
    supporting = [source(1, VPB), source(2, CHRONICLE)]
    against = [source(3, OPENWIRE)]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.severity == "minor"


def test_dissent_from_a_supporting_group_is_minor() -> None:
    """An outlet hedging itself is one party changing its mind, not two in conflict."""
    supporting = [source(1, VPB), source(2, CHRONICLE)]
    against = [source(3, VPB, group="valdenia-public-broadcasting")]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.severity == "minor"


def test_severity_ordering_is_total_and_ascending() -> None:
    assert SEVERITIES == ("minor", "material", "fundamental")
    assert [SEVERITY_ORDER[s] for s in SEVERITIES] == [0, 1, 2]
    assert DISPUTING_SEVERITIES == frozenset({"material", "fundamental"})


def test_a_contradiction_record_carries_both_sides() -> None:
    supporting = [source(1, VPB)]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.supporting_source_ids == (sid(1),)
    assert found.contradicting_source_ids == (sid(2),)
    assert found.supporting_groups == ("valdenia-public-broadcasting",)


def test_a_contradiction_record_lists_every_supporting_document() -> None:
    """Not just the subset a rule used -- both sides must be weighable from the record."""
    supporting = [source(1, VPB, "official_primary"), source(2, CHRONICLE), source(3, MWS)]
    against = [source(4, SYNDICATE)]
    docs = supporting + against
    found = classify(claim(*supporting, against=tuple(against)), docs)
    assert found is not None
    assert found.rule is None
    assert found.supporting_source_ids == (sid(1), sid(2), sid(3))


# --- forcing `disputed` ---------------------------------------------------------------


def test_material_contradiction_forces_disputed_on_a_verified_claim() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    subject = claim(*supporting, against=tuple(against))

    assert evaluate_claim(subject, docs).status == "verified"

    outcome = resolve_claim(subject, docs)
    assert outcome.contradiction is not None
    assert outcome.contradiction.severity == "material"
    assert outcome.status == "disputed"
    assert outcome.rule == "C2+X1"


def test_fundamental_contradiction_forces_disputed() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, MWS, "official_primary")]
    docs = supporting + against
    outcome = resolve_claim(claim(*supporting, against=tuple(against)), docs)
    assert outcome.contradiction is not None
    assert outcome.contradiction.severity == "fundamental"
    assert outcome.status == "disputed"


def test_minor_contradiction_does_not_move_the_status() -> None:
    """A tier-D aggregator must not hold a veto over a well-sourced record."""
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, OPENWIRE)]
    docs = supporting + against
    outcome = resolve_claim(claim(*supporting, against=tuple(against)), docs)
    assert outcome.contradiction is not None
    assert outcome.contradiction.severity == "minor"
    assert outcome.status == "verified"


def test_severity_never_upgrades_a_status() -> None:
    """A grading of disagreement is not a warrant for belief."""
    supporting = [source(1, OPENWIRE)]
    against = [source(2, VPB, "official_primary")]
    docs = supporting + against
    outcome = resolve_claim(claim(*supporting, against=tuple(against)), docs)
    assert outcome.decision.status == "refuted"
    assert outcome.status == "refuted"


def test_severity_never_touches_a_retracted_claim() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    outcome = resolve_claim(
        claim(*supporting, against=tuple(against), status="retracted"), docs
    )
    assert outcome.status == "retracted"


def test_material_dissent_on_an_unverified_claim_still_disputes_it() -> None:
    supporting = [source(1, TRADE_SIGNAL), source(2, OPENWIRE)]
    against = [source(3, VPB)]
    docs = supporting + against
    outcome = resolve_claim(claim(*supporting, against=tuple(against)), docs)
    assert outcome.decision.status == "corroborated"
    assert outcome.status == "disputed"


# --- event-level report ---------------------------------------------------------------


def test_peripheral_contradiction_does_not_dispute_the_event() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, MWS, "official_primary")]
    docs = supporting + against
    peripheral = claim(*supporting, against=tuple(against), core=False, seed=2)
    core = claim(supporting[0], seed=1)

    report = contradiction_report(event([core, peripheral], docs))
    assert report.max_severity == "fundamental"
    assert report.forced_status is None
    assert forces_dispute(report.contradictions) is False
    assert forces_dispute(report.contradictions, core_only=False) is True


def test_core_contradiction_disputes_the_event() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    report = contradiction_report(
        event([claim(*supporting, against=tuple(against))], docs)
    )
    assert report.forced_status == "disputed"
    assert derive_status(
        [{"id": cid(1), "status": "verified", "core": True}],
        forced_dispute=bool(report.forced_status),
    ).status == "disputed"


def test_clean_event_reports_nothing() -> None:
    docs = [source(1, VPB, "official_primary")]
    report = contradiction_report(event([claim(*docs)], docs))
    assert report.contradictions == ()
    assert report.max_severity is None
    assert report.forced_status is None
    assert max_severity(()) is None


def test_report_outcomes_are_sorted_by_claim_id() -> None:
    docs = [source(1, VPB, "official_primary"), source(2, CHRONICLE)]
    claims = [claim(*docs, seed=9), claim(*docs, seed=3), claim(*docs, seed=6)]
    report = contradiction_report(event(claims, docs))
    ids = [outcome.claim_id for outcome in report.outcomes]
    assert ids == sorted(ids)


def test_report_never_mutates_the_event() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    subject = event([claim(*supporting, against=tuple(against))], docs)
    before = copy.deepcopy(subject)

    contradiction_report(subject)

    assert subject == before


# --- the invariant: preserve both, never average --------------------------------------


def test_contradiction_preserves_both_claims_and_never_averages() -> None:
    """Dev guide §12.4. Two incompatible quantities stay two incompatible quantities.

    The README's own worked example is a casualty estimate moving from 20 to 43. If a source
    says 20 and another says 43, the ledger holds both and records that they conflict. It
    must never publish 31.5 -- a figure no source asserted, that no source can be held to,
    and whose provenance is a function call.
    """
    low_source = source(1, VPB)
    high_source = source(2, CHRONICLE)
    docs = [low_source, high_source]

    low = claim(
        low_source,
        against=(high_source,),
        text="The estimate is 20.",
        claim_type="quantity",
        seed=1,
    )
    high = claim(
        high_source,
        against=(low_source,),
        text="The estimate is 43.",
        claim_type="quantity",
        seed=2,
    )
    subject = event([low, high], docs)

    report = contradiction_report(subject)

    # Both claims survive, individually addressable, with their own text intact.
    assert len(report.outcomes) == 2
    assert {outcome.claim_id for outcome in report.outcomes} == {cid(1), cid(2)}
    assert [c["text"] for c in subject["claims"]] == ["The estimate is 20.", "The estimate is 43."]

    # Both are recorded as contested, and each contradiction names the other side.
    assert len(report.contradictions) == 2
    assert all(item.severity == "material" for item in report.contradictions)
    assert report.forced_status == "disputed"
    by_claim = {item.claim_id: item for item in report.contradictions}
    assert by_claim[cid(1)].contradicting_source_ids == (sid(2),)
    assert by_claim[cid(2)].contradicting_source_ids == (sid(1),)

    # No reconciled value is produced anywhere in the report.
    rendered = repr(report)
    for invented in ("31.5", "31,5", "'31'", "21.5"):
        assert invented not in rendered
    assert "20" in low["text"] and "43" in high["text"]


def test_neither_side_is_dropped_when_one_has_more_sources() -> None:
    """The system does not pick a winner on source count -- only on published rules."""
    majority = [source(1, VPB), source(2, CHRONICLE), source(3, MWS)]
    minority = [source(4, SYNDICATE)]
    docs = majority + minority

    subject = claim(*majority, against=tuple(minority))
    outcome = resolve_claim(subject, docs)

    assert outcome.decision.support.rule == "R2"
    assert outcome.decision.dissent.rule is None
    assert outcome.contradiction is not None
    assert outcome.contradiction.severity == "material"
    assert outcome.contradiction.contradicting_source_ids == (sid(4),)
    assert outcome.status == "disputed"


@pytest.mark.parametrize("severity", sorted(DISPUTING_SEVERITIES))
def test_disputing_severities_all_force_dispute(severity: str) -> None:
    from gitnews.policy.contradiction import Contradiction

    item = Contradiction(
        claim_id=cid(1),
        core=True,
        severity=severity,  # type: ignore[arg-type]
        reason="synthetic",
        rule=None,
        contradicting_source_ids=(sid(2),),
        contradicting_groups=("kestrel-chronicle",),
        supporting_source_ids=(sid(1),),
        supporting_groups=("valdenia-public-broadcasting",),
    )
    assert forces_dispute([item]) is True
    assert max_severity([item]) == severity
