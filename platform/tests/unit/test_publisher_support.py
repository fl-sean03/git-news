"""Shared helpers for the publisher unit tests. Contains no tests itself.

Two things live here: schema-valid record factories built inline (the publisher's tests must
not depend on the shared fixture corpus, which is written by a different agent in parallel),
and a repair for a bug in the shared schema loader.
"""

from __future__ import annotations

import json
from typing import Any

from gitnews.publisher.context import BuildContext

BUILD_TIME = "2026-07-19T19:00:00Z"
BUILD_ID = "bld_01K0A2Z6RMTH7N4J9W8G5A2M8X"

EVT_A = "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P"
EVT_B = "evt_01K0A2Z6RMTH7N4J9W8G5A2M2Q"
EVT_C = "evt_01K0A2Z6RMTH7N4J9W8G5A2M3R"

CLM_A = "clm_01K0A2Z6RMTH7N4J9W8G5A2N1R"
SRC_A = "src_01K0A2Z6RMTH7N4J9W8G5A2P1V"
SRC_B = "src_01K0A2Z6RMTH7N4J9W8G5A2P2W"
PUB_A = "pub_01K0A2Z6RMTH7N4J9W8G5A2Q1X"
COR_A = "cor_01K0A2Z6RMTH7N4J9W8G5A2R1Y"


def repair_schema_registry() -> None:
    """Make ``gitnews.schemas`` able to validate anything at all.

    ``gitnews/schemas/__init__.py::_registry`` calls::

        Resource.from_contents(contents, default_specification=Draft202012Validator.META_SCHEMA)

    ``META_SCHEMA`` is a plain ``dict``. ``from_contents`` calls ``.detect()`` on whatever it
    is handed, so *every* call to ``validate``/``validate_or_raise`` raises
    ``AttributeError: 'dict' object has no attribute 'detect'`` -- no record in the system can
    be validated. The fix is one line: ``default_specification=DRAFT202012``.

    That file is owned by the orchestrator (BUILD_PLAN 3.2), so it is repaired here at test
    time rather than edited. Delete this function once the loader is fixed; the publisher's
    production path already calls the real ``validate_or_raise``.
    """
    import gitnews.schemas as schemas
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    def _registry() -> Any:
        resources = []
        for path in sorted(schemas.schema_dir().glob("*.json")):
            contents = json.loads(path.read_text(encoding="utf-8"))
            resource = Resource.from_contents(contents, default_specification=DRAFT202012)
            if "$id" in contents:
                resources.append((contents["$id"], resource))
            resources.append((path.name, resource))
        return Registry().with_resources(resources)

    schemas._registry = _registry  # type: ignore[assignment]
    schemas.validator_for.cache_clear()


def context(**overrides: Any) -> BuildContext:
    kwargs: dict[str, Any] = {"build_time": BUILD_TIME, "build_id": BUILD_ID}
    kwargs.update(overrides)
    return BuildContext(**kwargs)


def event(event_id: str = EVT_A, **overrides: Any) -> dict[str, Any]:
    """A schema-valid event. Every entity is invented (BUILD_PLAN 2.10)."""
    record: dict[str, Any] = {
        "id": event_id,
        "version": 1,
        "slug": "valdenia-kestrel-basin-seismic",
        "headline": "Valdenian Geological Institute reports seismic activity in the Kestrel Basin",
        "summary": (
            "The Valdenian Geological Institute recorded an offshore seismic event in the "
            "Kestrel Basin. The Kestrel Port Authority reported no damage to port facilities."
        ),
        "status": "developing",
        "language": "en",
        "first_seen": "2026-07-19T15:00:00Z",
        "last_updated": "2026-07-19T18:00:00Z",
        "importance": 0.5,
        "confidence": 0.8,
        "topics": ["science", "world"],
        "locations": ["XA"],
        "entities": [
            {"id": "org-valdenian-geological-institute", "name": "Valdenian Geological Institute", "type": "organization"},
            {"id": "geo-xa", "name": "Valdenia", "type": "country"},
        ],
        "claims": [claim()],
        "sources": [source(SRC_A), source(SRC_B, group="meridian-wire-service")],
        "independent_source_count": 2,
        "last_change_type": "added",
        "supersedes": None,
        "superseded_by": None,
        "merged_from": [],
        "split_into": [],
        "ranking_hints": {"novelty": 0.8, "persistence": 0.6},
        "schema_version": "0.1.0",
        "data_status": "fixture",
        "provenance": {
            "build_id": BUILD_ID,
            "code_version": "0.1.0",
            "ruleset_version": "v1",
            "schema_version": "0.1.0",
        },
    }
    record.update(overrides)
    return record


def claim(claim_id: str = CLM_A, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": claim_id,
        "text": "The institute recorded an offshore seismic event in the Kestrel Basin.",
        "claim_type": "occurrence",
        "status": "corroborated",
        "confidence": 0.8,
        "core": True,
        "human_reviewed": False,
        "first_seen": "2026-07-19T15:00:00Z",
        "last_evaluated": "2026-07-19T18:00:00Z",
        "ruleset_version": "v1",
        "extractor_version": "claims-0.1.0",
        "evidence": [
            {"source_id": SRC_B, "stance": "supports", "span_hash": "sha256-16:d02e88ab37e655a8"},
            {"source_id": SRC_A, "stance": "supports", "span_hash": "sha256-16:c736c13df21d2218"},
        ],
    }
    record.update(overrides)
    return record


def source(source_id: str = SRC_A, *, group: str = "valdenia-public-broadcasting", **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": source_id,
        "publisher_id": PUB_A,
        "publisher_name": "Valdenia Public Broadcasting",
        "reliability_tier": "A",
        "url": "https://vpb.example/news/2026/07/19/kestrel-basin-seismic",
        "title": "Institute records offshore event in the Kestrel Basin",
        "published_at": "2026-07-19T14:55:00Z",
        "retrieved_at": "2026-07-19T15:00:00Z",
        "source_type": "primary_reporting",
        "independence_group": group,
        "language": "en",
        "content_hash": "sha256:" + "3" * 64,
    }
    record.update(overrides)
    return record


def publisher(publisher_id: str = PUB_A, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": publisher_id,
        "name": "Valdenia Public Broadcasting",
        "reliability_tier": "A",
        "ownership_group": "valdenia-public-broadcasting",
        "independence_group": "valdenia-public-broadcasting",
        "homepage": "https://vpb.example/",
        "country": "XA",
        "access_method": "rss",
        "last_policy_review": "2026-07-01T00:00:00Z",
    }
    record.update(overrides)
    return record


def correction(event_id: str = EVT_A, correction_id: str = COR_A, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "id": correction_id,
        "event_id": event_id,
        "published_at": "2026-07-19T18:30:00Z",
        "correction_type": "quantity",
        "previous_value": "magnitude 6.1",
        "corrected_value": "magnitude 6.4",
        "reason": "The institute revised the preliminary magnitude after reprocessing station data.",
        "evidence_urls": ["https://vgi.example/bulletins/2026-07-19-magnitude-revision"],
        "schema_version": "0.1.0",
        "data_status": "fixture",
    }
    record.update(overrides)
    return record


#: The eleven global weights (BUILD_PLAN 2.8). Supplied by the ranking layer in production;
#: pinned here so the publisher's tests do not depend on a module built in parallel.
GLOBAL_WEIGHTS = {
    "affected_population": 0.13,
    "economic_consequence": 0.12,
    "escalation_potential": 0.08,
    "geographic_scope": 0.09,
    "institutional_consequence": 0.12,
    "irreversibility": 0.08,
    "novelty": 0.06,
    "persistence": 0.05,
    "policy_significance": 0.1,
    "scientific_significance": 0.07,
    "security_consequence": 0.1,
}

COMPONENTS = {
    "affected_population": 0.081,
    "confidence_penalty": -0.006,
    "duplication_penalty": -0.01,
    "economic_consequence": 0.042,
    "escalation_potential": 0.02,
    "geographic_scope": 0.043,
    "institutional_consequence": 0.066,
    "irreversibility": 0.056,
    "novelty": 0.048,
    "persistence": 0.03,
    "policy_significance": 0.03,
    "scientific_significance": 0.063,
    "security_consequence": 0.02,
}
