"""FixtureStore mechanics, on objects built inline.

Everything here is constructed in the test rather than read from ``platform/fixtures/``.
The corpus is checked separately (``test_store_corpus.py``); a loader tested only against a
corpus that passes proves nothing about what it rejects, and what it rejects is the whole
reason it validates on load.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gitnews.core import content_hash
from gitnews.schemas import SCHEMA_VERSION, SchemaValidationError
from gitnews.store import FixtureIntegrityError, FixtureStore, RecordNotFound

STEM = "01K0A2Z6RMTH7N4J9W8G5A2"
PUB_A = f"pub_{STEM}T01"
PUB_B = f"pub_{STEM}T02"
SRC_A = f"src_{STEM}T03"
SRC_B = f"src_{STEM}T04"
EVT_A = f"evt_{STEM}T05"
EVT_B = f"evt_{STEM}T06"
CLM_A = f"clm_{STEM}T07"
COR_A = f"cor_{STEM}T08"
BLD_A = f"bld_{STEM}T09"

TS = "2026-07-19T12:00:00Z"


def publisher(publisher_id: str = PUB_A, *, name: str = "Valdenia Public Broadcasting",
              tier: str = "A", group: str = "valdenia-public-broadcasting") -> dict[str, Any]:
    return {
        "access_method": "rss",
        "country": "XA",
        "homepage": "https://vpb.example/",
        "id": publisher_id,
        "independence_group": group,
        "last_policy_review": TS,
        "name": name,
        "ownership_group": group,
        "reliability_tier": tier,
    }


def registry(*publishers: dict[str, Any]) -> dict[str, Any]:
    return {
        "data_status": "fixture",
        "generated_at": TS,
        "publishers": list(publishers) or [publisher()],
        "schema_version": SCHEMA_VERSION,
    }


def document(source_id: str = SRC_A, *, publisher_id: str = PUB_A, body: str = "body one",
             group: str = "valdenia-public-broadcasting", tier: str = "A",
             name: str = "Valdenia Public Broadcasting") -> dict[str, Any]:
    url = f"https://vpb.example/{source_id}"
    return {
        "canonical_url": url,
        "connector_version": "rss-0.1.0",
        "content_hash": content_hash(body),
        "data_status": "fixture",
        "fetched_url": url,
        "id": source_id,
        "independence_group": group,
        "language": "en",
        "license": "CC-BY-4.0",
        "normalized_text_hash": content_hash(body),
        "parse_status": "ok",
        "paywalled": False,
        "published_at": TS,
        "publisher_id": publisher_id,
        "publisher_name": name,
        "quotation_limit": 300,
        "redistribution": "quote_limited",
        "reliability_tier": tier,
        "retrieved_at": TS,
        "robots_state": "allowed",
        "schema_version": SCHEMA_VERSION,
        "source_type": "primary_reporting",
        "title": f"Report {source_id[-3:]}",
        "url": url,
    }


def embedded(doc: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "content_hash", "id", "independence_group", "language", "published_at",
        "publisher_id", "publisher_name", "reliability_tier", "retrieved_at",
        "source_type", "title", "url",
    )
    return {field: doc[field] for field in fields}


def event(
    event_id: str = EVT_A,
    *,
    version: int = 1,
    docs: list[dict[str, Any]] | None = None,
    claims: list[dict[str, Any]] | None = None,
    first_seen: str = TS,
    confidence: float = 0.8,
    independent_source_count: int | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    docs = docs if docs is not None else [document()]
    if claims is None:
        claims = [
            {
                "claim_type": "occurrence",
                "confidence": confidence,
                "core": True,
                "evidence": [{"source_id": d["id"], "stance": "supports"} for d in docs],
                "extractor_version": "claims-0.1.0",
                "first_seen": first_seen,
                "human_reviewed": False,
                "id": CLM_A,
                "last_evaluated": first_seen,
                "ruleset_version": "v1",
                "status": "corroborated",
                "text": "Something happened in Valdenia.",
            }
        ]
    core = [c["confidence"] for c in claims if c["core"]]
    derived_confidence = round(0.7 * (sum(core) / len(core)) + 0.3 * min(core), 3) if core else 0.0
    if independent_source_count is None:
        supporting = {
            e["source_id"] for c in claims for e in c["evidence"] if e["stance"] == "supports"
        }
        independent_source_count = len(
            {d["independence_group"] for d in docs if d["id"] in supporting}
        )
    record: dict[str, Any] = {
        "claims": claims,
        "confidence": derived_confidence,
        "data_status": "fixture",
        "entities": [],
        "first_seen": first_seen,
        "headline": "Something happened in Valdenia",
        "id": event_id,
        "importance": 0.4,
        "independent_source_count": independent_source_count,
        "last_updated": first_seen,
        "locations": ["XA"],
        "provenance": {
            "build_id": BLD_A,
            "code_version": "0.1.0",
            "ruleset_version": "v1",
            "schema_version": SCHEMA_VERSION,
        },
        "schema_version": SCHEMA_VERSION,
        "sources": [embedded(d) for d in docs],
        "status": "developing",
        "summary": "A synthetic development in Valdenia, used only to exercise the store.",
        "topics": ["world"],
        "version": version,
    }
    record.update(overrides)
    return record


def correction(**overrides: Any) -> dict[str, Any]:
    record = {
        "claim_id": CLM_A,
        "corrected_value": "51",
        "correction_type": "quantity",
        "data_status": "fixture",
        "event_id": EVT_A,
        "evidence_urls": ["https://vpb.example/notice"],
        "id": COR_A,
        "previous_value": "43",
        "published_at": TS,
        "reason": "The published schedule gives 51.",
        "schema_version": SCHEMA_VERSION,
    }
    record.update(overrides)
    return record


def store(**overrides: Any) -> FixtureStore:
    kwargs: dict[str, Any] = {
        "registry": registry(),
        "source_documents": [document()],
        "event_history": {EVT_A: [event()]},
    }
    kwargs.update(overrides)
    return FixtureStore(**kwargs)


# -- loading -----------------------------------------------------------------------------


def test_a_valid_corpus_loads() -> None:
    s = store()
    assert len(s.list_events()) == 1
    assert len(s.list_publishers()) == 1
    assert len(s.list_source_documents()) == 1
    assert s.list_corrections() == []


def test_from_directory_reads_the_expected_layout(tmp_path: Path) -> None:
    _write_corpus(tmp_path)
    s = FixtureStore.from_directory(tmp_path)
    assert [e["id"] for e in s.list_events()] == [EVT_A, EVT_B]
    assert [p["id"] for p in s.list_publishers()] == [PUB_A]
    assert [d["id"] for d in s.list_source_documents()] == [SRC_A, SRC_B]
    assert [c["id"] for c in s.list_corrections()] == [COR_A]


def test_from_directory_rejects_a_missing_root(tmp_path: Path) -> None:
    with pytest.raises(FixtureIntegrityError, match="not a directory"):
        FixtureStore.from_directory(tmp_path / "nope")


def test_from_directory_rejects_malformed_json(tmp_path: Path) -> None:
    (tmp_path / "events").mkdir()
    (tmp_path / "events" / "broken.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(FixtureIntegrityError, match="not valid JSON"):
        FixtureStore.from_directory(tmp_path)


def test_reference_data_loads_no_events(tmp_path: Path) -> None:
    _write_corpus(tmp_path)
    s = FixtureStore.reference_data(tmp_path)
    assert s.list_events() == []
    assert s.list_corrections() == []
    assert len(s.list_source_documents()) == 2
    assert len(s.list_publishers()) == 1


def test_an_empty_store_is_legal() -> None:
    s = FixtureStore()
    assert s.list_events() == []
    assert repr(s).startswith("FixtureStore(events=0")


# -- ordering ----------------------------------------------------------------------------


def test_every_list_method_sorts_regardless_of_input_order() -> None:
    doc_a, doc_b = document(SRC_A), document(SRC_B)
    later = correction(id=f"cor_{STEM}T10", published_at="2026-07-19T13:00:00Z")
    s = FixtureStore(
        registry=registry(publisher(PUB_B, name="Meridian Wire Service",
                                    group="meridian-wire-service"),
                          publisher(PUB_A)),
        source_documents=[doc_b, doc_a],
        event_history={
            EVT_B: [event(EVT_B, docs=[doc_b])],
            EVT_A: [event(EVT_A, docs=[doc_a])],
        },
        corrections=[later, correction()],
    )
    assert [p["id"] for p in s.list_publishers()] == [PUB_A, PUB_B]
    assert [d["id"] for d in s.list_source_documents()] == [SRC_A, SRC_B]
    assert [e["id"] for e in s.list_events()] == [EVT_A, EVT_B]
    assert [c["published_at"] for c in s.list_corrections()] == [TS, "2026-07-19T13:00:00Z"]


def test_corrections_sort_by_time_then_id() -> None:
    same_time = [
        correction(id=f"cor_{STEM}T12"),
        correction(id=f"cor_{STEM}T11"),
    ]
    s = store(corrections=same_time)
    assert [c["id"] for c in s.list_corrections()] == [f"cor_{STEM}T11", f"cor_{STEM}T12"]


# -- versions ----------------------------------------------------------------------------


def test_get_event_returns_the_current_version() -> None:
    s = store(event_history={EVT_A: [event(version=1), event(version=2), event(version=3)]})
    assert s.get_event(EVT_A)["version"] == 3


def test_event_versions_is_oldest_first() -> None:
    s = store(event_history={EVT_A: [event(version=1), event(version=2), event(version=3)]})
    assert [e["version"] for e in s.event_versions(EVT_A)] == [1, 2, 3]


def test_a_metadata_only_change_may_repeat_a_version() -> None:
    """``metadata_only`` deliberately does not bump ``version`` (DATA_MODEL §9.1).

    A history sorted by ``version`` would therefore not be a total order. Oldest-first
    insertion order is, which is why ``event_versions`` does not sort.
    """
    s = store(event_history={EVT_A: [event(version=1), event(version=1, importance=0.41)]})
    assert [e["importance"] for e in s.event_versions(EVT_A)] == [0.4, 0.41]


def test_a_version_going_backwards_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="version went backwards"):
        store(event_history={EVT_A: [event(version=3), event(version=2)]})


def test_first_seen_may_never_move() -> None:
    with pytest.raises(FixtureIntegrityError, match="first_seen moved"):
        store(
            event_history={
                EVT_A: [event(version=1), event(version=2, first_seen="2026-07-19T13:00:00Z")]
            }
        )


def test_a_history_holding_a_foreign_event_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="history contains a state"):
        store(event_history={EVT_A: [event(EVT_B)]})


def test_unknown_event_raises() -> None:
    with pytest.raises(RecordNotFound):
        store().get_event(EVT_B)


# -- immutability ------------------------------------------------------------------------


def test_returned_records_are_copies() -> None:
    s = store()
    first = s.get_event(EVT_A)
    first["headline"] = "mutated"
    first["claims"][0]["confidence"] = 0.0
    assert s.get_event(EVT_A)["headline"] == "Something happened in Valdenia"
    assert s.get_event(EVT_A)["claims"][0]["confidence"] == 0.8


def test_apply_returns_a_new_store_and_leaves_the_original_alone() -> None:
    original = store()
    updated = original.apply(events=[event(version=2, importance=0.5)])
    assert original.get_event(EVT_A)["version"] == 1
    assert updated.get_event(EVT_A)["version"] == 2
    assert len(original.event_versions(EVT_A)) == 1
    assert len(updated.event_versions(EVT_A)) == 2


def test_apply_can_introduce_a_new_event() -> None:
    updated = store().apply(events=[event(EVT_B, docs=[document()])])
    assert [e["id"] for e in updated.list_events()] == [EVT_A, EVT_B]


def test_apply_appends_corrections() -> None:
    updated = store().apply(corrections=[correction()])
    assert [c["id"] for c in updated.list_corrections()] == [COR_A]


# -- schema validation -------------------------------------------------------------------


def test_a_schema_invalid_event_is_rejected() -> None:
    with pytest.raises(SchemaValidationError):
        store(event_history={EVT_A: [event(status="not-a-status")]})


def test_an_event_with_an_undeclared_field_is_rejected() -> None:
    """``additionalProperties: false`` makes the removed README fields enforceable.

    ``freshness`` is the one that matters: stored on an event it would rewrite every event
    on every batch and destroy the diff as a signal (ADR-0006).
    """
    with pytest.raises(SchemaValidationError, match="freshness"):
        store(event_history={EVT_A: [event(freshness=0.97)]})


def test_a_schema_invalid_source_document_is_rejected() -> None:
    with pytest.raises(SchemaValidationError):
        store(source_documents=[document() | {"reliability_tier": "Z"}])


def test_a_schema_invalid_registry_is_rejected() -> None:
    with pytest.raises(SchemaValidationError):
        store(registry=registry() | {"schema_version": "9.9.9"})


def test_a_correction_with_no_evidence_is_rejected() -> None:
    """'Corrections require evidence' (README line 883) is a schema constraint, not advice."""
    with pytest.raises(SchemaValidationError):
        store(corrections=[correction(evidence_urls=[])])


# -- integrity ---------------------------------------------------------------------------


def test_live_data_status_is_rejected_in_a_fixture_corpus() -> None:
    with pytest.raises(FixtureIntegrityError, match="data_status"):
        store(event_history={EVT_A: [event(data_status="live")]})


def test_evidence_citing_a_source_the_event_does_not_carry_is_rejected() -> None:
    """The constraint claim.schema.json documents but JSON Schema cannot express."""
    claims = [
        {
            "claim_type": "occurrence",
            "confidence": 0.8,
            "core": True,
            "evidence": [{"source_id": SRC_B, "stance": "supports"}],
            "extractor_version": "claims-0.1.0",
            "first_seen": TS,
            "human_reviewed": False,
            "id": CLM_A,
            "last_evaluated": TS,
            "ruleset_version": "v1",
            "status": "corroborated",
            "text": "Something happened.",
        }
    ]
    with pytest.raises(FixtureIntegrityError, match="not in the event's sources"):
        store(event_history={EVT_A: [event(claims=claims, independent_source_count=0)]})


def test_a_source_whose_publisher_is_not_registered_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="not in the registry"):
        store(source_documents=[document(publisher_id=PUB_B)])


def test_a_denormalized_publisher_name_that_drifted_is_rejected() -> None:
    doc = document() | {"publisher_name": "Some Other Broadcaster"}
    with pytest.raises(FixtureIntegrityError, match="disagrees with"):
        store(source_documents=[doc], event_history={})


def test_an_embedded_source_that_drifted_from_its_document_is_rejected() -> None:
    doc = document()
    stale = event()
    stale["sources"][0]["title"] = "A different title"
    with pytest.raises(FixtureIntegrityError, match="disagrees with the source document"):
        store(source_documents=[doc], event_history={EVT_A: [stale]})


def test_a_wrong_independent_source_count_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="independent_source_count"):
        store(event_history={EVT_A: [event(independent_source_count=12)]})


def test_syndicated_copies_do_not_raise_the_independence_count() -> None:
    """Two documents, two publishers, one independence group: one confirmation."""
    wire = document(SRC_A, group="meridian-wire-service", publisher_id=PUB_A)
    copy = document(SRC_B, group="meridian-wire-service", publisher_id=PUB_A, body="body two")
    record = event(docs=[wire, copy])
    assert record["independent_source_count"] == 1
    s = store(source_documents=[wire, copy], event_history={EVT_A: [record]})
    assert s.get_event(EVT_A)["independent_source_count"] == 1


def test_a_contradicting_source_does_not_raise_the_independence_count() -> None:
    doc_a, doc_b = document(SRC_A), document(SRC_B, group="meridian-wire-service", body="two")
    claims = [
        {
            "claim_type": "quantity",
            "confidence": 0.8,
            "core": True,
            "evidence": [
                {"source_id": SRC_A, "stance": "supports"},
                {"source_id": SRC_B, "stance": "contradicts"},
            ],
            "extractor_version": "claims-0.1.0",
            "first_seen": TS,
            "human_reviewed": False,
            "id": CLM_A,
            "last_evaluated": TS,
            "ruleset_version": "v1",
            "status": "disputed",
            "text": "The figure is 900.",
        }
    ]
    record = event(docs=[doc_a, doc_b], claims=claims)
    assert record["independent_source_count"] == 1
    store(source_documents=[doc_a, doc_b], event_history={EVT_A: [record]})


def test_a_wrong_confidence_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="confidence"):
        store(event_history={EVT_A: [event(confidence=0.8) | {"confidence": 0.99}]})


def test_confidence_is_zero_with_no_core_claims() -> None:
    record = event(claims=[], independent_source_count=0)
    record["confidence"] = 0.0
    store(event_history={EVT_A: [record]})


def test_a_wrong_duplication_ratio_is_rejected() -> None:
    record = event(ranking_hints={"duplication_ratio": 0.5})
    with pytest.raises(FixtureIntegrityError, match="duplication_ratio"):
        store(event_history={EVT_A: [record]})


def test_duplication_ratio_counts_shared_normalized_hashes() -> None:
    wire = document(SRC_A, body="one text")
    copy = document(SRC_B, body="one text")
    record = event(docs=[wire, copy], ranking_hints={"duplication_ratio": 1.0})
    store(source_documents=[wire, copy], event_history={EVT_A: [record]})


def test_unsorted_claims_are_rejected() -> None:
    base = event()
    second = dict(base["claims"][0])
    second["id"] = f"clm_{STEM}T99"
    base["claims"] = [second, base["claims"][0]]
    with pytest.raises(FixtureIntegrityError, match=r"claims\[\] is not in its declared sort"):
        store(event_history={EVT_A: [base]})


def test_unsorted_topics_are_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match=r"topics\[\]"):
        store(event_history={EVT_A: [event(topics=["world", "science"])]})


def test_unsorted_evidence_is_rejected() -> None:
    doc_a, doc_b = document(SRC_A), document(SRC_B, body="two")
    record = event(docs=[doc_a, doc_b])
    record["claims"][0]["evidence"] = [
        {"source_id": SRC_B, "stance": "supports"},
        {"source_id": SRC_A, "stance": "supports"},
    ]
    with pytest.raises(FixtureIntegrityError, match="evidence"):
        store(source_documents=[doc_a, doc_b], event_history={EVT_A: [record]})


def test_duplicate_source_document_ids_are_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="duplicate source document id"):
        store(source_documents=[document(), document()])


def test_two_files_claiming_the_same_event_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "events").mkdir()
    for name in ("a.json", "b.json"):
        (tmp_path / "events" / name).write_text(json.dumps(event()), encoding="utf-8")
    with pytest.raises(FixtureIntegrityError, match="more than one file"):
        FixtureStore.from_directory(tmp_path)


def test_a_correction_for_an_unknown_event_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="is not in the store"):
        store(corrections=[correction(event_id=EVT_B)])


def test_a_correction_for_an_unknown_claim_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="does not appear in any version"):
        store(corrections=[correction(claim_id=f"clm_{STEM}T98")])


def test_a_correction_may_target_a_claim_from_an_earlier_version() -> None:
    """History over overwrite: a correction points at what was said, not only at now."""
    dropped = event(version=1)
    current = event(version=2, claims=[], independent_source_count=0)
    current["confidence"] = 0.0
    s = store(event_history={EVT_A: [dropped, current]}, corrections=[correction()])
    assert [c["id"] for c in s.list_corrections()] == [COR_A]


# -- helpers -----------------------------------------------------------------------------


def _write_corpus(root: Path) -> None:
    doc_a, doc_b = document(SRC_A), document(SRC_B, body="body two")
    (root / "registry").mkdir(parents=True)
    (root / "registry" / "publishers.json").write_text(json.dumps(registry()), encoding="utf-8")
    (root / "source_documents").mkdir()
    for doc in (doc_a, doc_b):
        (root / "source_documents" / f"{doc['id']}.json").write_text(
            json.dumps(doc), encoding="utf-8"
        )
    (root / "events").mkdir()
    for record in (event(EVT_A, docs=[doc_a]), event(EVT_B, docs=[doc_b])):
        (root / "events" / f"{record['id']}.json").write_text(
            json.dumps(record), encoding="utf-8"
        )
    (root / "corrections").mkdir()
    (root / "corrections" / "one.json").write_text(json.dumps(correction()), encoding="utf-8")
