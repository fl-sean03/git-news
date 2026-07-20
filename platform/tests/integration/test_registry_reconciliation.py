"""The registry is authoritative over the copies on source documents (ADR-0016).

``publisher_name`` and ``reliability_tier`` are denormalized onto every source document so a
consumer can read one event file without joining a second one. That copy is only safe if
something compares it to the registry, because confirmation ruleset v1 reads the tier *off
the document*: a publisher demoted in the registry but not on the documents would keep
satisfying R1, R2 and R3 indefinitely, and the ledger would publish confirmations its own
methodology no longer supports.

``independence_group`` is deliberately not reconciled. It is a property of the document, not
the publisher -- a syndicated copy is not independent of the story it reproduces even though
its publisher is normally its own group -- and the fixture corpus depends on that difference.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gitnews.publisher.gitio import (
    PublicationAborted,
    _published_registry,
    _registry_drift_failures,
)

REGISTRY: dict[str, dict[str, Any]] = {
    "pub_01K0A2Z6RMTH7N4J9W8G5A2M6V": {
        "id": "pub_01K0A2Z6RMTH7N4J9W8G5A2M6V",
        "name": "Meridian Wire Service",
        "reliability_tier": "A",
        "independence_group": "meridian-wire-service",
    }
}


def _event(**overrides: Any) -> dict[str, Any]:
    source = {
        "id": "src_01K0A2Z6RMTH7N4J9W8G5A2D05",
        "publisher_id": "pub_01K0A2Z6RMTH7N4J9W8G5A2M6V",
        "publisher_name": "Meridian Wire Service",
        "reliability_tier": "A",
        "independence_group": "meridian-wire-service",
    }
    source.update(overrides)
    return {"sources": [source]}


def test_a_document_agreeing_with_the_registry_passes() -> None:
    assert _registry_drift_failures("events/x.json", _event(), REGISTRY) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [("reliability_tier", "B"), ("publisher_name", "Meridian Wire Svc")],
)
def test_a_stale_publisher_fact_aborts_the_build(field: str, value: str) -> None:
    failures = _registry_drift_failures("events/x.json", _event(**{field: value}), REGISTRY)
    assert len(failures) == 1
    assert field in failures[0]
    assert repr(value) in failures[0], "the failure must name the value it found"


def test_a_demoted_tier_is_caught_even_though_the_name_still_matches() -> None:
    """The case that matters: a tier demotion is invisible in every other field.

    Nothing else about the document changes when a publisher is downgraded from A to B, so
    if this check does not catch it, nothing does -- and every claim verified under R1 on
    that publisher stays verified on a tier the registry no longer grants.
    """
    failures = _registry_drift_failures("events/x.json", _event(reliability_tier="B"), REGISTRY)
    assert failures and "reliability_tier" in failures[0]


def test_a_source_citing_an_unregistered_publisher_aborts_the_build() -> None:
    event = _event(publisher_id="pub_01K0A2Z6RMTH7N4J9W8G5A2ZZZ")
    failures = _registry_drift_failures("events/x.json", event, REGISTRY)
    assert failures and "not in the published registry" in failures[0]


def test_independence_group_is_not_reconciled(fixture_dir: Path) -> None:
    """A syndicated copy must be allowed to differ from its publisher's default.

    Asserted against the real corpus rather than a constructed example, because this is the
    one place where "the document disagrees with the registry" is the *correct* state, and a
    future tightening of the check would silently break the corroboration count.
    """
    registry = {
        p["id"]: p
        for p in json.loads((fixture_dir / "registry/publishers.json").read_text())["publishers"]
    }
    documents = [
        json.loads(p.read_text()) for p in sorted((fixture_dir / "source_documents").glob("*.json"))
    ]
    syndicated = [
        d
        for d in documents
        if d["independence_group"] != registry[d["publisher_id"]]["independence_group"]
    ]
    assert syndicated, "the corpus no longer contains a syndicated copy"

    for document in syndicated:
        event = {"sources": [document]}
        assert _registry_drift_failures("events/x.json", event, registry) == [], (
            f"{document['id']} is wire copy carrying the originator's independence group; "
            "reconciling that field would merge or split independence groups wrongly"
        )


def test_the_real_corpus_reconciles_cleanly(fixture_dir: Path) -> None:
    registry = {
        p["id"]: p
        for p in json.loads((fixture_dir / "registry/publishers.json").read_text())["publishers"]
    }
    events = [json.loads(p.read_text()) for p in sorted((fixture_dir / "events").glob("*.json"))]
    assert events, "no events to check"
    failures = [f for e in events for f in _registry_drift_failures(e["id"], e, registry)]
    assert failures == []


def test_the_check_is_skipped_when_no_registry_is_published() -> None:
    """A build with no registry artifact must not fail every source for being unknown.

    Reconciliation compares against the registry *in this build*. Absent one there is
    nothing to compare against, and inventing a failure would block builds that legitimately
    publish no registry.
    """
    assert _registry_drift_failures("events/x.json", _event(reliability_tier="D"), {}) == []


def test_published_registry_indexes_the_registry_artifact() -> None:
    class _Artifact:
        path = "sources/registry.json"

        def records(self) -> list[dict[str, Any]]:
            return [{"publishers": list(REGISTRY.values())}]

    indexed = _published_registry([_Artifact()])  # type: ignore[list-item]
    assert set(indexed) == set(REGISTRY)


def test_publication_aborted_is_the_failure_mode() -> None:
    """The check feeds `integrity_check`, whose contract is to abort rather than warn."""
    assert issubclass(PublicationAborted, RuntimeError)
