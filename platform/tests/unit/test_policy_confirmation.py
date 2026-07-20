"""Confirmation ruleset v1: each rule firing, each rule NOT firing, and the sensitive bar.

All entities are from the shared synthetic world (BUILD_PLAN 2.10) -- Valdenia, Meridia, the
Kestrel Islands. No real publisher, country, or organization appears here, and every URL uses
an RFC 2606 reserved domain.
"""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from gitnews.core import encode_ulid, make_id
from gitnews.policy.confirmation import (
    CONFIRMING_TIERS,
    R2_MIN_GROUPS,
    RULE_IDS,
    RULESET_VERSION,
    SENSITIVE_DOMAINS,
    SENSITIVE_R2_MIN_GROUPS,
    evaluate,
    evaluate_claim,
    is_sensitive,
    min_independence_groups,
)
from gitnews.policy.independence import CONTRADICTS, SUPPORTS
from gitnews.schemas import load_schema, schema_dir

FIXED_MS = 1_784_000_000_000


def _event_validator() -> Draft202012Validator:
    """A validator over the real public schemas, with cross-file ``$ref`` resolution.

    Built here rather than through ``gitnews.schemas.validate_or_raise`` because that
    function's registry is currently constructed with ``default_specification=`` set to the
    meta-schema *dict* instead of a ``referencing`` ``Specification``, so every call raises
    ``AttributeError: 'dict' object has no attribute 'detect'``. The schemas themselves are
    fine; the loader is not. Reported to the orchestrator, who owns that file. This helper
    reads the same files from the same directory, so the contract being checked is identical.
    """
    resources = []
    for path in sorted(schema_dir().glob("*.json")):
        contents = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(contents, default_specification=DRAFT202012)
        if "$id" in contents:
            resources.append((contents["$id"], resource))
        resources.append((path.name, resource))
    return Draft202012Validator(
        load_schema("event"), registry=Registry().with_resources(resources)
    )

# The synthetic publisher registry: (name, tier, independence group).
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
    """An EmbeddedSource for the synthetic world.

    ``group`` overrides the publisher's own independence group, which is how syndication is
    expressed: two different mastheads carrying one wire report share a group.
    """
    name, tier, default_group = publisher
    return {
        "id": sid(seed),
        "publisher_id": make_id("pub", _ulid(200 + seed)),
        "publisher_name": name,
        "title": f"Synthetic bulletin {seed}",
        "url": f"https://vpb.example/bulletin/{seed}",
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
    human_reviewed: bool = False,
    claim_type: str = "occurrence",
    seed: int = 1,
) -> dict[str, object]:
    evidence = [{"source_id": doc["id"], "stance": SUPPORTS} for doc in supporting]
    evidence += [{"source_id": doc["id"], "stance": CONTRADICTS} for doc in against]
    return {
        "id": cid(seed),
        "text": "The Valdenian Geological Institute recorded a magnitude 5.4 tremor.",
        "claim_type": claim_type,
        "status": status,
        "confidence": 0.5,
        "core": core,
        "evidence": evidence,
        "first_seen": "2026-07-19T17:10:00Z",
        "last_evaluated": "2026-07-19T17:10:00Z",
        "extractor_version": "v1",
        "ruleset_version": RULESET_VERSION,
        "human_reviewed": human_reviewed,
    }


# --- the factories must produce records the public contract accepts ------------------


def test_synthetic_records_validate_against_the_public_schema() -> None:
    """If the factories drift from schema 0.1.0 every assertion below tests fiction."""
    docs = (source(1, VPB, "official_primary"), source(2, CHRONICLE))
    event = {
        "id": make_id("evt", _ulid(1)),
        "version": 1,
        "headline": "Valdenian Geological Institute reports a tremor",
        "summary": "A synthetic event in the Valdenia fixture world.",
        "status": "developing",
        "first_seen": "2026-07-19T17:00:00Z",
        "last_updated": "2026-07-19T17:30:00Z",
        "importance": 0.4,
        "confidence": 0.5,
        "topics": ["science"],
        "entities": [],
        "locations": ["XA"],
        "claims": [claim(*docs)],
        "sources": list(docs),
        "independent_source_count": 2,
        "schema_version": "0.1.0",
        "data_status": "fixture",
        "provenance": {
            "build_id": make_id("bld", _ulid(9)),
            "code_version": "0.1.0",
            "ruleset_version": RULESET_VERSION,
            "schema_version": "0.1.0",
        },
    }
    errors = sorted(
        _event_validator().iter_errors(event),
        key=lambda e: (list(map(str, e.absolute_path)), e.message),
    )
    assert errors == [], [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in errors]


# --- constants ----------------------------------------------------------------------


def test_pinned_constants_match_the_contract() -> None:
    assert RULE_IDS == ("R1", "R2", "R3", "R4")
    assert CONFIRMING_TIERS == frozenset({"A", "B"})
    assert R2_MIN_GROUPS == 2
    assert SENSITIVE_R2_MIN_GROUPS == 3
    assert SENSITIVE_DOMAINS == frozenset(
        {"conflict", "elections", "mass_casualty", "criminal_allegation"}
    )
    assert RULESET_VERSION == "confirmation-v1"


def test_is_sensitive_ignores_unrecognised_domains() -> None:
    assert is_sensitive(["conflict"]) is True
    assert is_sensitive(["weather", "sport"]) is False
    assert is_sensitive([]) is False
    assert min_independence_groups(False) == 2
    assert min_independence_groups(True) == 3


# --- R1 ------------------------------------------------------------------------------


def test_r1_fires_on_official_primary_from_tier_a() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is True
    assert decision.rule == "R1"
    assert decision.source_ids == (sid(1),)
    assert decision.independence_groups == ("valdenia-public-broadcasting",)


def test_r1_does_not_fire_on_official_primary_from_tier_b() -> None:
    docs = [source(1, CHRONICLE, "official_primary")]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R1").satisfied is False


def test_r1_does_not_fire_on_tier_a_that_is_not_official_primary() -> None:
    docs = [source(1, VPB, "primary_reporting")]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R1").satisfied is False


# --- R2 ------------------------------------------------------------------------------


def test_r2_fires_on_two_distinct_groups_tier_a_and_b() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE)]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is True
    assert decision.rule == "R2"
    assert decision.independence_groups == (
        "kestrel-chronicle",
        "valdenia-public-broadcasting",
    )


def test_r2_does_not_fire_on_two_documents_in_one_group() -> None:
    """The whole point: syndication is not corroboration."""
    docs = [
        source(1, MWS),
        source(2, SYNDICATE, group="meridian-wire-service"),
    ]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R2").independence_groups == ("meridian-wire-service",)


def test_ten_syndicated_copies_are_one_confirmation_not_ten() -> None:
    """README line 416, METHODOLOGY §6. Ten mastheads, one wire report, one group."""
    docs = [
        source(seed, MWS if seed % 2 else SYNDICATE, group="meridian-wire-service")
        for seed in range(1, 11)
    ]
    decision = evaluate(claim(*docs), docs)
    assert len(docs) == 10
    assert decision.verified is False
    r2 = _rule(decision, "R2")
    assert r2.independence_groups == ("meridian-wire-service",)
    assert len(r2.source_ids) == 10
    assert "1 distinct independence group(s)" in r2.reason


def test_r2_does_not_fire_when_the_second_group_is_tier_c() -> None:
    docs = [source(1, VPB), source(2, TRADE_SIGNAL)]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R2").independence_groups == ("valdenia-public-broadcasting",)


def test_tier_d_never_counts() -> None:
    docs = [source(1, OPENWIRE), source(2, OPENWIRE, group="another-aggregator")]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R2").independence_groups == ()


def test_a_source_with_no_independence_group_mints_no_group() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE, group="")]
    docs[1]["independence_group"] = ""
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False


# --- R3 ------------------------------------------------------------------------------


def test_r3_fires_on_direct_evidence_plus_independent_tier_b() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is True
    assert decision.rule == "R3"
    assert decision.source_ids == (sid(1), sid(2))


def test_r3_does_not_fire_when_the_corroborator_shares_the_group() -> None:
    """Otherwise one document satisfies both halves and R3 asserts nothing new."""
    docs = [
        source(1, CHRONICLE, "direct_evidence"),
        source(2, CHRONICLE, group="kestrel-chronicle"),
    ]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert "distinct independence groups" in _rule(decision, "R3").reason


def test_r3_does_not_fire_on_direct_evidence_alone() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence")]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R3").reason == "a direct_evidence document but no tier A/B corroboration"


def test_r3_does_not_fire_without_direct_evidence() -> None:
    docs = [source(1, CHRONICLE)]
    decision = evaluate(claim(*docs), docs)
    assert _rule(decision, "R3").reason == "no direct_evidence document"


# --- R4 ------------------------------------------------------------------------------


def test_r4_fires_on_recorded_human_review() -> None:
    docs = [source(1, OPENWIRE)]
    decision = evaluate(claim(*docs, human_reviewed=True), docs)
    assert decision.verified is True
    assert decision.rule == "R4"
    assert decision.source_ids == ()


def test_r4_does_not_fire_without_approval() -> None:
    docs = [source(1, OPENWIRE)]
    decision = evaluate(claim(*docs), docs)
    assert decision.verified is False
    assert _rule(decision, "R4").satisfied is False


def test_r4_can_be_supplied_out_of_band() -> None:
    docs = [source(1, OPENWIRE)]
    decision = evaluate(claim(*docs), docs, human_approved=True)
    assert decision.rule == "R4"


def test_r4_never_fires_on_the_contradicting_stance() -> None:
    """One approval must not become a self-cancelling dispute."""
    docs = [source(1, VPB, "official_primary"), source(2, OPENWIRE)]
    subject = claim(docs[0], against=(docs[1],), human_reviewed=True)
    dissent = evaluate(subject, docs, stance=CONTRADICTS, human_approved=None)
    assert dissent.verified is False
    assert _rule(dissent, "R4").satisfied is False


# --- precedence and auditability -----------------------------------------------------


def test_r1_takes_precedence_over_r2() -> None:
    docs = [source(1, VPB, "official_primary"), source(2, CHRONICLE)]
    decision = evaluate(claim(*docs), docs)
    assert decision.rule == "R1"
    assert _rule(decision, "R2").satisfied is True


def test_every_rule_is_reported_whether_or_not_it_fired() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate(claim(*docs), docs)
    assert tuple(e.rule for e in decision.evaluations) == RULE_IDS
    assert all(e.reason for e in decision.evaluations)
    assert decision.ruleset_version == RULESET_VERSION


def test_unresolvable_evidence_is_not_credited() -> None:
    """An edge pointing at a document the event does not carry confirms nothing."""
    known = source(1, VPB)
    ghost = source(99, CHRONICLE)
    decision = evaluate(claim(known, ghost), [known])
    assert decision.verified is False
    assert decision.source_ids == (sid(1),)


def test_evidence_ids_are_sorted_not_authored_order() -> None:
    docs = [source(5, VPB), source(2, CHRONICLE)]
    decision = evaluate(claim(*docs), docs)
    assert decision.source_ids == tuple(sorted(decision.source_ids))


# --- sensitive-domain override -------------------------------------------------------


@pytest.mark.parametrize("domain", sorted(SENSITIVE_DOMAINS))
def test_sensitive_domain_rejects_r3(domain: str) -> None:
    """R3 alone is never sufficient in a sensitive domain (METHODOLOGY §4.1)."""
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    subject = claim(*docs)

    assert evaluate(subject, docs).rule == "R3"

    decision = evaluate(subject, docs, domains=[domain])
    assert decision.verified is False
    assert decision.sensitive is True
    assert _rule(decision, "R3").reason.startswith("R3 is never sufficient")


def test_sensitive_domain_requires_three_groups_for_r2() -> None:
    two = [source(1, VPB), source(2, CHRONICLE)]
    assert evaluate(claim(*two), two).rule == "R2"

    decision = evaluate(claim(*two), two, domains=["elections"])
    assert decision.verified is False
    assert "3 required in a sensitive domain" in _rule(decision, "R2").reason


def test_sensitive_domain_accepts_r2_with_three_groups() -> None:
    three = [source(1, VPB), source(2, CHRONICLE), source(3, MWS)]
    decision = evaluate(claim(*three), three, domains=["conflict"])
    assert decision.verified is True
    assert decision.rule == "R2"
    assert len(decision.independence_groups) == 3


def test_sensitive_domain_still_accepts_r1() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate(claim(*docs), docs, domains=["mass_casualty"])
    assert decision.rule == "R1"


def test_sensitive_domain_still_accepts_r4() -> None:
    docs = [source(1, OPENWIRE)]
    decision = evaluate(claim(*docs, human_reviewed=True), docs, domains=["criminal_allegation"])
    assert decision.rule == "R4"


def test_sensitivity_can_only_raise_the_bar() -> None:
    """There is no argument that lowers it: passing sensitive=True never verifies more."""
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    subject = claim(*docs)
    relaxed = evaluate(subject, docs, sensitive=False)
    strict = evaluate(subject, docs, sensitive=True)
    assert relaxed.verified is True
    assert strict.verified is False


def test_sensitive_flag_and_domains_are_ored() -> None:
    docs = [source(1, TRADE_SIGNAL, "direct_evidence"), source(2, CHRONICLE)]
    assert evaluate(claim(*docs), docs, sensitive=True, domains=[]).sensitive is True
    assert evaluate(claim(*docs), docs, sensitive=False, domains=["conflict"]).sensitive is True


# --- claim status (METHODOLOGY §7) ---------------------------------------------------


def test_supporting_rule_only_is_verified() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate_claim(claim(*docs), docs)
    assert decision.status == "verified"
    assert decision.rule == "C2"
    assert decision.support.rule == "R1"


def test_both_sides_satisfy_a_rule_is_disputed() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, MWS, "official_primary")]
    docs = supporting + against
    decision = evaluate_claim(claim(*supporting, against=tuple(against)), docs)
    assert decision.status == "disputed"
    assert decision.rule == "C1"


def test_contradiction_alone_satisfying_a_rule_is_refuted() -> None:
    supporting = [source(1, OPENWIRE)]
    against = [source(2, VPB, "official_primary")]
    docs = supporting + against
    decision = evaluate_claim(claim(*supporting, against=tuple(against)), docs)
    assert decision.status == "refuted"
    assert decision.rule == "C3"


def test_several_sources_none_qualifying_is_corroborated() -> None:
    docs = [source(1, TRADE_SIGNAL), source(2, OPENWIRE)]
    decision = evaluate_claim(claim(*docs), docs)
    assert decision.status == "corroborated"
    assert decision.rule == "C4"


def test_one_unqualifying_source_is_proposed() -> None:
    docs = [source(1, OPENWIRE)]
    decision = evaluate_claim(claim(*docs), docs)
    assert decision.status == "proposed"
    assert decision.rule == "C5"


def test_a_retracted_claim_is_never_re_derived() -> None:
    """A withdrawal is a governance act; the ruleset must not reverse it."""
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate_claim(claim(*docs, status="retracted"), docs)
    assert decision.status == "retracted"
    assert decision.rule == "C0"


def test_claim_decision_keeps_dissent_that_changed_nothing() -> None:
    supporting = [source(1, VPB, "official_primary")]
    against = [source(2, OPENWIRE)]
    docs = supporting + against
    decision = evaluate_claim(claim(*supporting, against=tuple(against)), docs)
    assert decision.status == "verified"
    assert decision.dissent.source_ids == (sid(2),)


def test_contradicting_evidence_is_judged_by_the_same_ruleset() -> None:
    """A lower bar for dissent would let one outlet destabilize a sourced record."""
    supporting = [source(1, VPB), source(2, CHRONICLE)]
    against = [source(3, MWS), source(4, SYNDICATE)]
    docs = supporting + against
    decision = evaluate_claim(claim(*supporting, against=tuple(against)), docs)
    assert decision.support.rule == "R2"
    assert decision.dissent.rule == "R2"
    assert decision.status == "disputed"


def test_claim_decision_carries_core_and_sensitivity() -> None:
    docs = [source(1, VPB, "official_primary")]
    decision = evaluate_claim(claim(*docs, core=False), docs, domains=["conflict"])
    assert decision.core is False
    assert decision.sensitive is True


def _rule(decision: object, rule_id: str) -> object:
    """The evaluation record for one rule, whether or not it fired."""
    return next(e for e in decision.evaluations if e.rule == rule_id)  # type: ignore[attr-defined]
