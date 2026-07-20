"""`independent_source_count` per BUILD_PLAN 2.4, and the syndication case it exists for."""

from __future__ import annotations

from gitnews.core import encode_ulid, make_id
from gitnews.policy.confirmation import RULESET_VERSION
from gitnews.policy.independence import (
    CONTRADICTS,
    STANCES,
    SUPPORTS,
    dangling_evidence_source_ids,
    event_independent_source_count,
    evidence_source_ids,
    groups_of,
    independent_source_count,
    index_sources,
    resolve_evidence,
)

FIXED_MS = 1_784_000_000_000

VPB = ("Valdenia Public Broadcasting", "A", "valdenia-public-broadcasting")
MWS = ("Meridian Wire Service", "A", "meridian-wire-service")
CHRONICLE = ("The Kestrel Chronicle", "B", "kestrel-chronicle")
SYNDICATE = ("Continental News Syndicate", "B", "continental-news-syndicate")
OPENWIRE = ("Openwire Aggregator", "D", "openwire-aggregator")


def _ulid(seed: int) -> str:
    return encode_ulid(FIXED_MS, bytes([0] * 8 + [seed >> 8, seed & 0xFF]))


def sid(seed: int) -> str:
    return make_id("src", _ulid(seed))


def source(
    seed: int, publisher: tuple[str, str, str], *, group: str | None = None
) -> dict[str, object]:
    name, tier, default_group = publisher
    return {
        "id": sid(seed),
        "publisher_id": make_id("pub", _ulid(900 + seed)),
        "publisher_name": name,
        "title": f"Synthetic bulletin {seed}",
        "url": f"https://openwire.example/item/{seed}",
        "published_at": "2026-07-19T17:00:00Z",
        "retrieved_at": "2026-07-19T17:05:00Z",
        "source_type": "primary_reporting",
        "independence_group": group or default_group,
        "reliability_tier": tier,
        "language": "en",
        "content_hash": "sha256:" + f"{seed:064x}",
    }


def claim(
    *supporting: dict[str, object],
    against: tuple[dict[str, object], ...] = (),
    seed: int = 1,
    extra_edges: tuple[dict[str, object], ...] = (),
) -> dict[str, object]:
    evidence = [{"source_id": doc["id"], "stance": SUPPORTS} for doc in supporting]
    evidence += [{"source_id": doc["id"], "stance": CONTRADICTS} for doc in against]
    evidence += list(extra_edges)
    return {
        "id": make_id("clm", _ulid(seed)),
        "text": "A synthetic assertion.",
        "claim_type": "occurrence",
        "status": "proposed",
        "confidence": 0.5,
        "core": True,
        "evidence": evidence,
        "first_seen": "2026-07-19T17:10:00Z",
        "last_evaluated": "2026-07-19T17:10:00Z",
        "extractor_version": "v1",
        "ruleset_version": RULESET_VERSION,
        "human_reviewed": False,
    }


def test_stance_vocabulary_is_closed() -> None:
    assert STANCES == ("contradicts", "supports")


def test_distinct_groups_are_counted_once_each() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE), source(3, MWS)]
    assert independent_source_count(docs, [claim(*docs)]) == 3


def test_ten_syndicated_copies_count_as_one() -> None:
    """README line 416. The count is of parties, not of files."""
    docs = [source(seed, SYNDICATE, group="meridian-wire-service") for seed in range(1, 11)]
    assert len(docs) == 10
    assert independent_source_count(docs, [claim(*docs)]) == 1


def test_contradicting_documents_do_not_raise_the_count() -> None:
    supporting = [source(1, VPB)]
    against = [source(2, CHRONICLE)]
    docs = supporting + against
    assert independent_source_count(docs, [claim(*supporting, against=tuple(against))]) == 1


def test_documents_supporting_nothing_do_not_raise_the_count() -> None:
    cited = source(1, VPB)
    uncited = source(2, CHRONICLE)
    assert independent_source_count([cited, uncited], [claim(cited)]) == 1


def test_groups_are_pooled_across_claims() -> None:
    a, b = source(1, VPB), source(2, CHRONICLE)
    claims = [claim(a, seed=1), claim(b, seed=2)]
    assert independent_source_count([a, b], claims) == 2


def test_one_group_supporting_several_claims_still_counts_once() -> None:
    a = source(1, VPB)
    claims = [claim(a, seed=1), claim(a, seed=2), claim(a, seed=3)]
    assert independent_source_count([a], claims) == 1


def test_a_source_without_a_group_is_not_a_group() -> None:
    ungrouped = source(1, VPB)
    ungrouped["independence_group"] = ""
    assert independent_source_count([ungrouped], [claim(ungrouped)]) == 0


def test_no_claims_means_no_independent_sources() -> None:
    assert independent_source_count([source(1, VPB)], []) == 0


def test_event_helper_recomputes_rather_than_trusting_the_stored_field() -> None:
    docs = [source(seed, SYNDICATE, group="meridian-wire-service") for seed in range(1, 6)]
    event = {
        "sources": docs,
        "claims": [claim(*docs)],
        "independent_source_count": 5,  # authored, wrong, and ignored
    }
    assert event_independent_source_count(event) == 1


def test_dangling_edges_are_reported_not_credited() -> None:
    known = source(1, VPB)
    event = {
        "sources": [known],
        "claims": [
            claim(
                known,
                extra_edges=({"source_id": sid(42), "stance": SUPPORTS},),
            )
        ],
    }
    assert event_independent_source_count(event) == 1
    assert dangling_evidence_source_ids(event) == (sid(42),)


def test_a_well_formed_event_has_no_dangling_edges() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE)]
    event = {"sources": docs, "claims": [claim(docs[0], against=(docs[1],))]}
    assert dangling_evidence_source_ids(event) == ()


def test_dangling_detection_covers_both_stances() -> None:
    known = source(1, VPB)
    event = {
        "sources": [known],
        "claims": [
            claim(
                known,
                extra_edges=({"source_id": sid(77), "stance": CONTRADICTS},),
            )
        ],
    }
    assert dangling_evidence_source_ids(event) == (sid(77),)


def test_evidence_ids_are_deduplicated_and_sorted() -> None:
    doc = source(5, VPB)
    subject = claim(doc, extra_edges=({"source_id": doc["id"], "stance": SUPPORTS},))
    assert evidence_source_ids(subject) == (sid(5),)

    high, low = source(9, VPB), source(2, CHRONICLE)
    assert evidence_source_ids(claim(high, low)) == (sid(2), sid(9))


def test_groups_of_is_sorted_and_deduplicated() -> None:
    docs = [source(1, MWS), source(2, VPB), source(3, MWS, group="meridian-wire-service")]
    assert groups_of(docs) == ("meridian-wire-service", "valdenia-public-broadcasting")


def test_index_accepts_a_list_or_an_index() -> None:
    docs = [source(1, VPB), source(2, CHRONICLE)]
    from_list = index_sources(docs)
    assert index_sources(from_list) == from_list
    assert set(from_list) == {sid(1), sid(2)}


def test_resolve_evidence_returns_documents_in_sorted_id_order() -> None:
    docs = [source(7, VPB), source(3, CHRONICLE)]
    resolved = resolve_evidence(claim(*docs), docs)
    assert [doc["id"] for doc in resolved] == [sid(3), sid(7)]


def test_resolve_evidence_separates_the_stances() -> None:
    supporting = [source(1, VPB)]
    against = [source(2, OPENWIRE)]
    docs = supporting + against
    subject = claim(*supporting, against=tuple(against))
    assert [d["id"] for d in resolve_evidence(subject, docs, SUPPORTS)] == [sid(1)]
    assert [d["id"] for d in resolve_evidence(subject, docs, CONTRADICTS)] == [sid(2)]
