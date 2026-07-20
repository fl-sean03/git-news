"""Deterministic generator for the GIT News fixture corpus (guide §35.2-35.4).

Run it to rewrite ``platform/fixtures/`` in place:

    python platform/fixtures/build_corpus.py

**Why a generator and not hand-written JSON.** Half the fields in an event are *derived*:
``confidence`` from core claims, ``independent_source_count`` from independence groups,
``importance`` from the eleven ranking features, ``duplication_ratio`` from normalized text
hashes. Hand-authoring those means hand-authoring values that silently stop matching their
own definitions -- and the fixture corpus is the ground truth every golden test is measured
against, so a wrong derived value there is a wrong answer everywhere. Here each one is
computed from the same formula the platform uses. ``FixtureStore`` then re-derives all of
them on load, so the corpus is checked by code that does not share this file's arithmetic.

**Why the IDs are constants.** Golden output is byte-compared. A ULID minted at build time
would change on every run and no golden file could ever be stable. The table below is the
whole of the corpus's identity, assigned once, and nothing here calls ``new_ulid``,
``random`` or ``now()``.

**Fixture safety (BUILD_PLAN §2.10).** This repository is public. Every country here is an
ISO 3166-1 user-assigned code (XA Valdenia, XB Meridia, XC Kestrel Islands), every
publisher and organisation is invented, every URL is under an RFC 2606 ``.example`` domain,
and every record carries ``"data_status": "fixture"``. Nothing in this corpus may be
mistakable for a statement about the real world.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Final

from gitnews.core import (
    canonical_json,
    content_hash,
    hours_between,
    normalize_text,
    score,
    span_hash,
)
from gitnews.schemas import SCHEMA_VERSION

FIXTURE_ROOT: Final = Path(__file__).resolve().parent

CODE_VERSION: Final = "0.1.0"
RULESET_VERSION: Final = "v1"
EXTRACTOR_VERSION: Final = "claims-0.1.0"

# ---------------------------------------------------------------------------------------
# Identity table. Hand-assigned, never generated.
#
# Every ULID shares one 23-character stem so that the varying part of an identifier is the
# part a human reads in a diff. The stem's leading 10 characters are the ULID's 48-bit
# millisecond timestamp; it is shared with schema/examples/ so the public examples and this
# corpus look like they came from the same system, which they did.
# ---------------------------------------------------------------------------------------

STEM: Final = "01K0A2Z6RMTH7N4J9W8G5A2"


def _id(prefix: str, tail: str) -> str:
    return f"{prefix}_{STEM}{tail}"


# Publishers. VPB and MWS reuse the identifiers already frozen into
# schema/examples/source-registry.example.json -- the same named publisher must not have
# two identities in one repository.
PUB_VPB: Final = _id("pub", "M5T")
PUB_MWS: Final = _id("pub", "M6V")
PUB_KESTREL_CHRONICLE: Final = _id("pub", "P03")
PUB_CONTINENTAL: Final = _id("pub", "P04")
PUB_TRADE_SIGNAL: Final = _id("pub", "P05")
PUB_OPENWIRE: Final = _id("pub", "P06")

# Source documents.
SRC_VPB_QUAKE: Final = _id("src", "D01")            # 1  primary reporting, tier A
SRC_KC_ADVISORY: Final = _id("src", "D02")          # 2  primary reporting, tier B
SRC_VPB_BULLETIN: Final = _id("src", "D03")         # 3  OFFICIAL PRIMARY
SRC_KC_TIDE_GAUGE: Final = _id("src", "D04")        # 4  DIRECT EVIDENCE
SRC_MWS_WIRE: Final = _id("src", "D05")             # 5  the wire story
SRC_CNS_SYNDICATED: Final = _id("src", "D06")       # 6  NEAR-DUPLICATE of 5
SRC_MWS_SCHEDULE: Final = _id("src", "D07")         # 7  press release
SRC_TSW_ANALYSIS: Final = _id("src", "D08")         # 8  CONTRADICTS 7 on a quantity
SRC_OPENWIRE_ROUNDUP: Final = _id("src", "D09")     # 9  TIER-D AGGREGATOR
SRC_KC_TRANSHIPMENT: Final = _id("src", "D10")      # 10 primary reporting, tier B

# Events.
EVT_ADVISORY: Final = _id("evt", "E01")     # added -> developing -> confirmed -> retracted
EVT_LICENSING: Final = _id("evt", "E02")    # corrected -> merged -> split
EVT_DUPLICATE: Final = _id("evt", "E03")    # the syndicated duplicate cluster; superseded
EVT_FIVE_AXIS: Final = _id("evt", "E04")    # split child; rank_changed
EVT_CONSULTATION: Final = _id("evt", "E05")  # split child

# Claims.
CLM_QUAKE: Final = _id("clm", "C01")
CLM_MAGNITUDE: Final = _id("clm", "C02")
CLM_PORT_SUSPENSION: Final = _id("clm", "C03")
CLM_SCHEDULE_REVISED: Final = _id("clm", "C04")
CLM_CATEGORY_COUNT: Final = _id("clm", "C05")
CLM_EXPORTER_COUNT: Final = _id("clm", "C06")
CLM_DUPLICATE_SCHEDULE: Final = _id("clm", "C07")
CLM_FIVE_AXIS: Final = _id("clm", "C08")
CLM_CONSULTATION: Final = _id("clm", "C09")
CLM_EFFECTIVE_DATE: Final = _id("clm", "C10")

# Corrections and builds.
COR_CATEGORY_COUNT: Final = _id("cor", "X01")
BUILD_IDS: Final = tuple(_id("bld", f"B{n:02d}") for n in range(1, 11))

# ---------------------------------------------------------------------------------------
# Timeline. Steps 1-8 all sit inside 2026-07-19 and before the pinned build_time
# 2026-07-19T19:00:00Z, so the whole corpus is inside the 72-hour active window at build.
#
# Steps 9 and 10 sit three days later, and that gap is the point of them. The 72-hour
# window is what ejects an event from ``latest.*``, and no arrangement of events on one
# afternoon can demonstrate an ejection; only elapsed time can. At ``s9`` every settled
# event has aged past 72 hours while the one ``developing`` event is still inside the
# 14-day extension, so the batch publishes four ``removed`` entries and rewrites nothing --
# which is exactly the shape of a window transition.
#
# Neither late step moves any event's ``last_updated``, so the corpus stays entirely in the
# past relative to the pinned build_time and the golden build's freshness scores are
# untouched.
# ---------------------------------------------------------------------------------------

T = {
    "s1": "2026-07-19T14:05:00Z",
    "s2": "2026-07-19T15:10:00Z",
    "s3": "2026-07-19T16:00:00Z",
    "s4": "2026-07-19T16:35:00Z",
    "s5": "2026-07-19T17:05:00Z",
    "s6": "2026-07-19T17:40:00Z",
    "s7": "2026-07-19T18:15:00Z",
    "s8": "2026-07-19T18:45:00Z",
    "s9": "2026-07-22T19:00:00Z",
    "s10": "2026-07-22T20:00:00Z",
}
REGISTRY_GENERATED_AT: Final = "2026-07-19T19:00:00Z"

# ---------------------------------------------------------------------------------------
# Ranking. The global profile from BUILD_PLAN §2.8. Restated here rather than imported from
# gitnews.ranking so the corpus does not depend on the module whose output it is used to
# test; if the two ever disagree, that disagreement is a finding, not a build failure.
# ---------------------------------------------------------------------------------------

GLOBAL_WEIGHTS: Final = {
    "affected_population": 0.13,
    "economic_consequence": 0.12,
    "escalation_potential": 0.08,
    "geographic_scope": 0.09,
    "institutional_consequence": 0.12,
    "irreversibility": 0.08,
    "novelty": 0.06,
    "persistence": 0.05,
    "policy_significance": 0.10,
    "scientific_significance": 0.07,
    "security_consequence": 0.10,
}


def importance_of(features: dict[str, float], confidence: float) -> float:
    """``clamp(sum(w*f) - 0.10*(1-confidence) - 0.05*duplication_ratio, 0, 1)``."""
    weighted = sum(GLOBAL_WEIGHTS[name] * features[name] for name in GLOBAL_WEIGHTS)
    penalties = 0.10 * (1.0 - confidence) + 0.05 * features.get("duplication_ratio", 0.0)
    return score(min(max(weighted - penalties, 0.0), 1.0))


def confidence_of(claims: list[dict[str, Any]]) -> float:
    """``0.7*mean(core) + 0.3*min(core)``, or 0.0 with no core claims (BUILD_PLAN §2.7)."""
    core = [c["confidence"] for c in claims if c["core"]]
    if not core:
        return score(0.0)
    return score(0.7 * (sum(core) / len(core)) + 0.3 * min(core))


# ---------------------------------------------------------------------------------------
# Source documents.
#
# Body text is present only to derive hashes and is never written to the corpus: near-
# duplicate detection needs the text, the public record may not republish it, so
# fingerprints are public and text is not (ADR-0013).
# ---------------------------------------------------------------------------------------

WIRE_BODY: Final = (
    "The Meridian Ministry of Trade published a revised controlled-equipment export "
    'schedule on Sunday, expanding licensing requirements for precision machining '
    'equipment. The ministry said the revision "covers additional categories of '
    'multi-axis machining centres" and takes effect on 1 August.'
)

# The syndicated copy as Continental News Syndicate ran it: typographic quotes, an en dash
# for the hyphen, and shouted intro caps. normalize_text folds NFKC, casefolds, strips
# punctuation and collapses whitespace, so both fold to the same fingerprint -- which is
# the whole point of the pair (README line 416).
SYNDICATED_BODY: Final = (
    "The Meridian Ministry of Trade published a revised controlled–equipment export "
    "schedule on Sunday, expanding licensing requirements for precision machining "
    "equipment. THE MINISTRY SAID the revision “covers additional categories of "
    "multi‑axis machining centres” and takes effect on 1 August."
)

_BODIES: Final = {
    SRC_VPB_QUAKE: (
        "The Valdenian Geological Institute said it recorded an offshore earthquake west "
        "of the Kestrel Basin shortly before 13:40 UTC. Preliminary analysis placed the "
        "event at moderate magnitude. No damage had been reported at the time of "
        "publication."
    ),
    SRC_KC_ADVISORY: (
        "The Kestrel Islands Port Authority issued a coastal wave advisory covering three "
        "port districts following an offshore earthquake west of the Kestrel Basin. "
        "Container operations at the Northgate terminal were suspended pending review. "
        "The Valdenian Geological Institute placed the event at magnitude 6.4."
    ),
    SRC_VPB_BULLETIN: (
        "Valdenian Geological Institute bulletin 2026-198. Reprocessing of regional "
        "station data revises the 19 July offshore event to magnitude 5.2. The revised "
        "solution places the rupture at greater depth than the preliminary estimate. No "
        "wave threat is expected on any Kestrel Islands coastline."
    ),
    SRC_KC_TIDE_GAUGE: (
        "Northgate terminal tide gauge record for 19 July 2026. Sea level departure from "
        "predicted tide remained within the instrument noise band for the six hours "
        "following the offshore event. No wave arrival was registered."
    ),
    SRC_MWS_WIRE: WIRE_BODY,
    SRC_CNS_SYNDICATED: SYNDICATED_BODY,
    SRC_MWS_SCHEDULE: (
        "Ministry of Trade notice. The revised controlled-equipment schedule covers 51 "
        "equipment categories, including five-axis machining centres, and takes effect on "
        "1 August 2026. The ministry estimates that approximately 900 registered "
        "exporters hold licences affected by the revision."
    ),
    SRC_TSW_ANALYSIS: (
        "The ministry's figure of approximately 900 affected exporters counts only holders "
        "of primary category licences. Adding secondary and transhipment endorsements "
        "brings the number to roughly 1,200 firms, a third more than the official "
        "estimate implies."
    ),
    SRC_OPENWIRE_ROUNDUP: (
        "Roundup: an offshore earthquake was reported west of the Kestrel Basin on 19 "
        "July. A coastal wave advisory covering three port districts is in effect. "
        "Aggregated from public wire and broadcast reports."
    ),
    SRC_KC_TRANSHIPMENT: (
        "Kestrel Islands transhipment operators are assessing the Meridian export "
        "licensing revision, which the Meridian Ministry of Trade published on Sunday. "
        "Operators handling Meridian-origin machining equipment expect additional "
        "documentation from 1 August."
    ),
}


PUBLISHERS: Final = [
    {
        "access_method": "rss",
        "country": "XA",
        "homepage": "https://vpb.example/",
        "id": PUB_VPB,
        "independence_group": "valdenia-public-broadcasting",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "license": "CC-BY-4.0",
        "name": "Valdenia Public Broadcasting",
        "ownership_group": "valdenia-public-broadcasting",
        "reliability_tier": "A",
        "robots_policy": "https://vpb.example/robots.txt",
        "terms_url": "https://vpb.example/terms",
    },
    {
        "access_method": "api",
        "country": "XB",
        "homepage": "https://mws.example/",
        "id": PUB_MWS,
        "independence_group": "meridian-wire-service",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "license": "publisher-terms",
        "name": "Meridian Wire Service",
        "ownership_group": "meridian-wire-service",
        "reliability_tier": "A",
        "terms_url": "https://mws.example/terms",
    },
    {
        "access_method": "rss",
        "country": "XC",
        "homepage": "https://kc.example/",
        "id": PUB_KESTREL_CHRONICLE,
        "independence_group": "kestrel-chronicle",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "name": "The Kestrel Chronicle",
        "ownership_group": "kestrel-chronicle",
        "reliability_tier": "B",
        "robots_policy": "https://kc.example/robots.txt",
    },
    {
        # Owned separately from Meridian Wire Service but runs its copy. ownership_group
        # and independence_group are different fields for exactly this case: the syndicated
        # document below carries the wire's independence group even though this publisher
        # has its own default.
        "access_method": "sitemap",
        "country": "XB",
        "homepage": "https://cns.example/",
        "id": PUB_CONTINENTAL,
        "independence_group": "continental-news-syndicate",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "name": "Continental News Syndicate",
        "ownership_group": "continental-news-group",
        "reliability_tier": "B",
        "robots_policy": "https://cns.example/robots.txt",
    },
    {
        "access_method": "atom",
        "country": "XB",
        "homepage": "https://tsw.example/",
        "id": PUB_TRADE_SIGNAL,
        "independence_group": "trade-signal-weekly",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "name": "Trade Signal Weekly",
        "ownership_group": "trade-signal-weekly",
        "reliability_tier": "C",
        "terms_url": "https://tsw.example/terms",
    },
    {
        "access_method": "json_feed",
        "country": "XC",
        "homepage": "https://ow.example/",
        "id": PUB_OPENWIRE,
        "independence_group": "openwire-aggregator",
        "last_policy_review": "2026-07-01T00:00:00Z",
        "license": "unknown",
        "name": "Openwire Aggregator",
        "ownership_group": "openwire-aggregator",
        "reliability_tier": "D",
    },
]

_PUBLISHER_BY_ID: Final = {p["id"]: p for p in PUBLISHERS}


def _document(
    *,
    doc_id: str,
    publisher_id: str,
    title: str,
    url: str,
    published_at: str,
    retrieved_at: str,
    source_type: str,
    independence_group: str | None = None,
    author: str | None = None,
    normalized_body: str | None = None,
    connector_version: str = "rss-0.1.0",
    license_: str = "publisher-terms",
    redistribution: str = "quote_limited",
    quotation_limit: int = 300,
    paywalled: bool = False,
    robots_state: str = "allowed",
    parse_status: str = "ok",
) -> dict[str, Any]:
    publisher = _PUBLISHER_BY_ID[publisher_id]
    body = _BODIES[doc_id]
    document: dict[str, Any] = {
        "canonical_url": url,
        "connector_version": connector_version,
        "content_hash": content_hash(body),
        "data_status": "fixture",
        "fetched_url": f"{url}?utm_source=gitnews",
        "id": doc_id,
        "independence_group": independence_group or publisher["independence_group"],
        "language": "en",
        "license": license_,
        "normalized_text_hash": content_hash(normalize_text(normalized_body or body)),
        "parse_status": parse_status,
        "paywalled": paywalled,
        "published_at": published_at,
        "publisher_id": publisher_id,
        "publisher_name": publisher["name"],
        "quotation_limit": quotation_limit,
        "redistribution": redistribution,
        "reliability_tier": publisher["reliability_tier"],
        "retrieved_at": retrieved_at,
        "robots_state": robots_state,
        "schema_version": SCHEMA_VERSION,
        "source_type": source_type,
        "title": title,
        "url": url,
    }
    if author is not None:
        document["author"] = author
    return document


SOURCE_DOCUMENTS: Final = [
    _document(
        doc_id=SRC_VPB_QUAKE,
        publisher_id=PUB_VPB,
        title="Offshore earthquake recorded west of the Kestrel Basin",
        url="https://vpb.example/news/2026/07/19/kestrel-basin-offshore-earthquake",
        published_at="2026-07-19T13:52:00Z",
        retrieved_at="2026-07-19T14:04:12Z",
        source_type="primary_reporting",
        license_="CC-BY-4.0",
        redistribution="full_text",
    ),
    _document(
        doc_id=SRC_KC_ADVISORY,
        publisher_id=PUB_KESTREL_CHRONICLE,
        title="Port authority issues coastal wave advisory for three districts",
        url="https://kc.example/2026/07/19/coastal-wave-advisory",
        published_at="2026-07-19T15:41:00Z",
        retrieved_at="2026-07-19T15:58:30Z",
        source_type="primary_reporting",
        author="H. Marlow",
    ),
    _document(
        doc_id=SRC_VPB_BULLETIN,
        publisher_id=PUB_VPB,
        title="Valdenian Geological Institute bulletin 2026-198: revised offshore magnitude",
        url="https://vpb.example/official/vgi/bulletins/2026-198",
        published_at="2026-07-19T16:48:00Z",
        retrieved_at="2026-07-19T16:59:41Z",
        source_type="official_primary",
        license_="CC-BY-4.0",
        redistribution="full_text",
    ),
    _document(
        doc_id=SRC_KC_TIDE_GAUGE,
        publisher_id=PUB_KESTREL_CHRONICLE,
        title="Northgate terminal tide gauge record, 19 July 2026",
        url="https://kc.example/records/2026/07/19/northgate-tide-gauge",
        published_at="2026-07-19T16:55:00Z",
        retrieved_at="2026-07-19T17:02:18Z",
        source_type="direct_evidence",
        parse_status="partial",
    ),
    _document(
        doc_id=SRC_MWS_WIRE,
        publisher_id=PUB_MWS,
        title="Meridia revises export licensing for precision machining equipment",
        url="https://mws.example/wire/2026/07/19/meridia-export-licensing",
        published_at="2026-07-19T15:02:00Z",
        retrieved_at="2026-07-19T15:09:40Z",
        source_type="primary_reporting",
        connector_version="api-0.1.0",
        quotation_limit=200,
    ),
    _document(
        # Same normalized fingerprint and same independence_group as the wire story above,
        # published by a separately-owned outlet. Two documents, one confirmation.
        doc_id=SRC_CNS_SYNDICATED,
        publisher_id=PUB_CONTINENTAL,
        title="Meridia revises export licensing for precision machining equipment",
        url="https://cns.example/world/2026/07/19/meridia-export-licensing",
        published_at="2026-07-19T16:20:00Z",
        retrieved_at="2026-07-19T16:31:07Z",
        source_type="secondary_reporting",
        independence_group="meridian-wire-service",
        connector_version="sitemap-0.1.0",
        quotation_limit=0,
        redistribution="metadata_only",
    ),
    _document(
        doc_id=SRC_MWS_SCHEDULE,
        publisher_id=PUB_MWS,
        title="Ministry of Trade notice: revised controlled-equipment schedule",
        url="https://mws.example/wire/2026/07/19/ministry-controlled-equipment-schedule",
        published_at="2026-07-19T16:26:00Z",
        retrieved_at="2026-07-19T16:33:52Z",
        source_type="press_release",
        connector_version="api-0.1.0",
        license_="CC-BY-4.0",
        redistribution="full_text",
    ),
    _document(
        doc_id=SRC_TSW_ANALYSIS,
        publisher_id=PUB_TRADE_SIGNAL,
        title="How many Meridian exporters are actually affected?",
        url="https://tsw.example/analysis/2026/07/19/meridia-licensing-exposure",
        published_at="2026-07-19T16:29:00Z",
        retrieved_at="2026-07-19T16:34:05Z",
        source_type="expert_analysis",
        author="R. Aldene",
        connector_version="atom-0.1.0",
        paywalled=True,
        quotation_limit=120,
    ),
    _document(
        doc_id=SRC_OPENWIRE_ROUNDUP,
        publisher_id=PUB_OPENWIRE,
        title="Roundup: offshore quake reported near the Kestrel Basin",
        url="https://ow.example/feed/2026/07/19/kestrel-basin-roundup",
        published_at="2026-07-19T14:58:00Z",
        retrieved_at="2026-07-19T15:08:11Z",
        source_type="aggregation",
        connector_version="json_feed-0.1.0",
        license_="unknown",
        redistribution="none",
        quotation_limit=0,
        robots_state="unknown",
        parse_status="partial",
    ),
    _document(
        doc_id=SRC_KC_TRANSHIPMENT,
        publisher_id=PUB_KESTREL_CHRONICLE,
        title="Kestrel transhipment operators weigh Meridian licensing changes",
        url="https://kc.example/2026/07/19/kestrel-transhipment-meridian-licensing",
        published_at="2026-07-19T17:24:00Z",
        retrieved_at="2026-07-19T17:35:29Z",
        source_type="primary_reporting",
        author="H. Marlow",
    ),
]

_DOCUMENT_BY_ID: Final = {d["id"]: d for d in SOURCE_DOCUMENTS}

#: An event's ``sources[]`` entry is a projection of the full document. Generated from it
#: rather than restated, so the two cannot drift (``FixtureStore`` checks that they have not).
_EMBEDDED_FIELDS: Final = (
    "content_hash",
    "id",
    "independence_group",
    "language",
    "published_at",
    "publisher_id",
    "publisher_name",
    "reliability_tier",
    "retrieved_at",
    "source_type",
    "title",
    "url",
)


def embedded(source_id: str) -> dict[str, Any]:
    document = _DOCUMENT_BY_ID[source_id]
    return {field: document[field] for field in _EMBEDDED_FIELDS}


# ---------------------------------------------------------------------------------------
# Claims and events.
# ---------------------------------------------------------------------------------------


def evidence(
    source_id: str, stance: str = "supports", quote: str | None = None
) -> dict[str, Any]:
    """One directed edge (ADR-0010).

    ``span_hash`` is always present, ``quote`` only where the document's own
    ``quotation_limit`` permits one. The 300-character schema cap is a ceiling, not a
    licence: whichever is lower wins.
    """
    edge: dict[str, Any] = {"source_id": source_id, "stance": stance}
    if quote is not None:
        limit = _DOCUMENT_BY_ID[source_id]["quotation_limit"]
        if len(quote) > limit:
            raise ValueError(
                f"{source_id}: quote is {len(quote)} chars, limit is {limit}"
            )
        edge["quote"] = quote
        edge["span_hash"] = span_hash(quote)
    else:
        edge["span_hash"] = span_hash(_BODIES[source_id])
    return edge


def claim(
    *,
    claim_id: str,
    text: str,
    claim_type: str,
    status: str,
    confidence: float,
    core: bool,
    edges: list[dict[str, Any]],
    first_seen: str,
    last_evaluated: str,
    human_reviewed: bool = False,
) -> dict[str, Any]:
    return {
        "claim_type": claim_type,
        "confidence": score(confidence),
        "core": core,
        "evidence": sorted(edges, key=lambda e: (e["source_id"], e["stance"])),
        "extractor_version": EXTRACTOR_VERSION,
        "first_seen": first_seen,
        "human_reviewed": human_reviewed,
        "id": claim_id,
        "last_evaluated": last_evaluated,
        "ruleset_version": RULESET_VERSION,
        "status": status,
        "text": text,
    }


def event(
    *,
    event_id: str,
    version: int,
    headline: str,
    summary: str,
    slug: str,
    status: str,
    first_seen: str,
    last_updated: str,
    step: int,
    claims: list[dict[str, Any]],
    source_ids: list[str],
    topics: list[str],
    locations: list[str],
    entities: list[dict[str, Any]],
    features: dict[str, float],
    last_change_type: str,
    supersedes: str | None = None,
    superseded_by: str | None = None,
    merged_from: list[str] | None = None,
    split_into: list[str] | None = None,
    resolution_note: str | None = None,
) -> dict[str, Any]:
    """Assemble one event state, deriving every derived field.

    ``supersedes``/``superseded_by`` are emitted as explicit nulls and ``merged_from``/
    ``split_into`` as empty arrays, so the object's shape never depends on its content: a
    supersession appears in the diff as a value change on a line that was already there,
    not as an inserted key.
    """
    sources = [embedded(sid) for sid in sorted(source_ids)]
    confidence = confidence_of(claims)

    duplicated_hashes = [
        _DOCUMENT_BY_ID[sid]["normalized_text_hash"] for sid in source_ids
    ]
    duplication_ratio = score(
        sum(1 for h in duplicated_hashes if duplicated_hashes.count(h) > 1)
        / len(duplicated_hashes)
    )
    hints = {**features, "duplication_ratio": duplication_ratio}

    supporting = {
        edge["source_id"]
        for c in claims
        for edge in c["evidence"]
        if edge["stance"] == "supports"
    }
    groups = {s["independence_group"] for s in sources if s["id"] in supporting}

    record: dict[str, Any] = {
        "claims": sorted(claims, key=lambda c: c["id"]),
        "confidence": confidence,
        "data_status": "fixture",
        "entities": sorted(entities, key=lambda e: e["id"]),
        "first_seen": first_seen,
        "headline": headline,
        "id": event_id,
        "importance": importance_of(hints, confidence),
        "independent_source_count": len(groups),
        "language": "en",
        "last_change_type": last_change_type,
        "last_updated": last_updated,
        "locations": sorted(locations),
        "merged_from": sorted(merged_from or []),
        "provenance": {
            "build_id": BUILD_IDS[step - 1],
            "code_version": CODE_VERSION,
            "ruleset_version": RULESET_VERSION,
            "schema_version": SCHEMA_VERSION,
        },
        "published_at": T[f"s{step}"],
        "ranking_hints": hints,
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "sources": sources,
        "split_into": sorted(split_into or []),
        "status": status,
        "summary": summary,
        "superseded_by": superseded_by,
        "supersedes": supersedes,
        "topics": sorted(topics),
        "version": version,
    }
    if resolution_note is not None:
        record["resolution_note"] = resolution_note
    return record


# -- shared event attributes -------------------------------------------------------------

ENT_VALDENIA = {"id": "geo-xa", "name": "Valdenia", "type": "country"}
ENT_MERIDIA = {"id": "geo-xb", "name": "Meridia", "type": "country"}
ENT_KESTREL = {"id": "geo-xc", "name": "Kestrel Islands", "type": "country"}
ENT_VGI = {
    "id": "org-valdenian-geological-institute",
    "name": "Valdenian Geological Institute",
    "type": "organization",
}
ENT_PORT_AUTHORITY = {
    "id": "org-kestrel-port-authority",
    "name": "Kestrel Port Authority",
    "type": "organization",
}
ENT_MINISTRY = {
    "id": "org-meridian-ministry-of-trade",
    "name": "Meridian Ministry of Trade",
    "type": "organization",
}
ENT_NORTHWIND = {
    "id": "org-northwind-semiconductor",
    "name": "Northwind Semiconductor",
    "type": "organization",
}
ENT_AURELIAN = {
    "id": "org-aurelian-dynamics",
    "name": "Aurelian Dynamics",
    "type": "organization",
}
ENT_CALDER = {
    "id": "org-calder-freight-group",
    "name": "Calder Freight Group",
    "type": "organization",
}

ADVISORY_ENTITIES = [ENT_VALDENIA, ENT_KESTREL, ENT_PORT_AUTHORITY, ENT_VGI]
ADVISORY_LOCATIONS = ["XA", "XA-KB", "XC"]
ADVISORY_TOPICS = ["science", "world"]
ADVISORY_SLUG = "kestrel-islands-coastal-wave-advisory"

LICENSING_ENTITIES = [ENT_MERIDIA, ENT_MINISTRY, ENT_NORTHWIND, ENT_AURELIAN]

ADVISORY_FEATURES = {
    "affected_population": 0.34,
    "economic_consequence": 0.22,
    "escalation_potential": 0.18,
    "geographic_scope": 0.30,
    "institutional_consequence": 0.26,
    "irreversibility": 0.15,
    "novelty": 0.72,
    "persistence": 0.24,
    "policy_significance": 0.20,
    "scientific_significance": 0.68,
    "security_consequence": 0.12,
}
LICENSING_FEATURES = {
    "affected_population": 0.28,
    "economic_consequence": 0.74,
    "escalation_potential": 0.30,
    "geographic_scope": 0.42,
    "institutional_consequence": 0.66,
    "irreversibility": 0.35,
    "novelty": 0.58,
    "persistence": 0.46,
    "policy_significance": 0.80,
    "scientific_significance": 0.12,
    "security_consequence": 0.40,
}
DUPLICATE_FEATURES = {
    "affected_population": 0.20,
    "economic_consequence": 0.60,
    "escalation_potential": 0.22,
    "geographic_scope": 0.35,
    "institutional_consequence": 0.50,
    "irreversibility": 0.30,
    "novelty": 0.30,
    "persistence": 0.15,
    "policy_significance": 0.70,
    "scientific_significance": 0.10,
    "security_consequence": 0.30,
}
FIVE_AXIS_FEATURES = {
    "affected_population": 0.24,
    "economic_consequence": 0.70,
    "escalation_potential": 0.26,
    "geographic_scope": 0.38,
    "institutional_consequence": 0.60,
    "irreversibility": 0.40,
    "novelty": 0.50,
    "persistence": 0.30,
    "policy_significance": 0.76,
    "scientific_significance": 0.10,
    "security_consequence": 0.44,
}
CONSULTATION_FEATURES = {
    "affected_population": 0.18,
    "economic_consequence": 0.40,
    "escalation_potential": 0.20,
    "geographic_scope": 0.30,
    "institutional_consequence": 0.48,
    "irreversibility": 0.20,
    "novelty": 0.62,
    "persistence": 0.22,
    "policy_significance": 0.64,
    "scientific_significance": 0.24,
    "security_consequence": 0.26,
}

ADVISORY_HEADLINE = (
    "Kestrel Islands port authority issues coastal wave advisory after offshore earthquake"
)
LICENSING_HEADLINE = (
    "Meridian Ministry of Trade revises export licensing for precision machining equipment"
)


# ---------------------------------------------------------------------------------------
# The eight scenario states (guide §35.4).
#
# Each function returns the full state of every event the step writes. The states are the
# whole timeline; nothing is stored as a diff, because the diff is what is under test.
# ---------------------------------------------------------------------------------------


def step_01_added() -> dict[str, Any]:
    """A signal enters the feed: one source, one unevaluated core claim."""
    advisory = event(
        event_id=EVT_ADVISORY,
        version=1,
        headline=ADVISORY_HEADLINE,
        summary=(
            "The Valdenian Geological Institute reported an offshore earthquake west of "
            "the Kestrel Basin. Initial broadcast reporting described a moderate event "
            "with no confirmed damage."
        ),
        slug=ADVISORY_SLUG,
        status="signal",
        first_seen=T["s1"],
        last_updated=T["s1"],
        step=1,
        claims=[
            claim(
                claim_id=CLM_QUAKE,
                text=(
                    "The Valdenian Geological Institute recorded an offshore earthquake "
                    "west of the Kestrel Basin."
                ),
                claim_type="occurrence",
                status="proposed",
                confidence=0.55,
                core=True,
                edges=[
                    evidence(
                        SRC_VPB_QUAKE,
                        quote=(
                            "The Valdenian Geological Institute said it recorded an "
                            "offshore earthquake west of the Kestrel Basin shortly "
                            "before 13:40 UTC."
                        ),
                    )
                ],
                first_seen=T["s1"],
                last_evaluated=T["s1"],
            )
        ],
        source_ids=[SRC_VPB_QUAKE],
        topics=ADVISORY_TOPICS,
        locations=ADVISORY_LOCATIONS,
        entities=ADVISORY_ENTITIES,
        features=ADVISORY_FEATURES,
        last_change_type="added",
    )
    return {
        "step": 1,
        "name": "added",
        "summary": (
            "A new event enters the feed as a signal: one tier-A source, one core claim "
            "nothing has yet evaluated."
        ),
        "events": [advisory],
        "corrections": [],
        "expected_change_types": {EVT_ADVISORY: "added"},
    }


def step_02_developing() -> dict[str, Any]:
    """More sources arrive but none of them can confirm anything.

    The second document is a tier-D aggregator. It raises the source count and the
    independence count and changes nothing about verification: rule R2 needs two distinct
    groups *both* in tier A or B, and an aggregator is neither. That is the distinction the
    step exists to make -- more coverage is not more confirmation.
    """
    advisory = event(
        event_id=EVT_ADVISORY,
        version=2,
        headline=ADVISORY_HEADLINE,
        summary=(
            "The Valdenian Geological Institute reported an offshore earthquake west of "
            "the Kestrel Basin. Aggregated reporting placed a coastal wave advisory over "
            "three Kestrel Islands port districts; the magnitude remained preliminary."
        ),
        slug=ADVISORY_SLUG,
        status="developing",
        first_seen=T["s1"],
        last_updated=T["s2"],
        step=2,
        claims=[
            claim(
                claim_id=CLM_QUAKE,
                text=(
                    "The Valdenian Geological Institute recorded an offshore earthquake "
                    "west of the Kestrel Basin."
                ),
                claim_type="occurrence",
                status="corroborated",
                confidence=0.72,
                core=True,
                edges=[
                    evidence(
                        SRC_VPB_QUAKE,
                        quote=(
                            "The Valdenian Geological Institute said it recorded an "
                            "offshore earthquake west of the Kestrel Basin shortly "
                            "before 13:40 UTC."
                        ),
                    ),
                    evidence(SRC_OPENWIRE_ROUNDUP),
                ],
                first_seen=T["s1"],
                last_evaluated=T["s2"],
            ),
            claim(
                claim_id=CLM_MAGNITUDE,
                text="The institute placed the offshore earthquake at magnitude 6.4.",
                claim_type="quantity",
                status="proposed",
                confidence=0.68,
                core=True,
                edges=[evidence(SRC_OPENWIRE_ROUNDUP)],
                first_seen=T["s2"],
                last_evaluated=T["s2"],
            ),
        ],
        source_ids=[SRC_VPB_QUAKE, SRC_OPENWIRE_ROUNDUP],
        topics=ADVISORY_TOPICS,
        locations=ADVISORY_LOCATIONS,
        entities=ADVISORY_ENTITIES,
        features=ADVISORY_FEATURES,
        last_change_type="modified",
    )
    licensing = event(
        event_id=EVT_LICENSING,
        version=1,
        headline=LICENSING_HEADLINE,
        summary=(
            "The Meridian Ministry of Trade published a revised controlled-equipment "
            "export schedule expanding licensing requirements for precision machining "
            "equipment."
        ),
        slug="meridia-export-licensing-revision",
        status="signal",
        first_seen=T["s2"],
        last_updated=T["s2"],
        step=2,
        claims=[
            claim(
                claim_id=CLM_SCHEDULE_REVISED,
                text=(
                    "The Meridian Ministry of Trade revised its controlled-equipment "
                    "export schedule."
                ),
                claim_type="policy_change",
                status="proposed",
                confidence=0.60,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_WIRE,
                        quote=(
                            "The Meridian Ministry of Trade published a revised "
                            "controlled-equipment export schedule on Sunday."
                        ),
                    )
                ],
                first_seen=T["s2"],
                last_evaluated=T["s2"],
            ),
            claim(
                claim_id=CLM_CATEGORY_COUNT,
                text="The revised schedule covers 43 equipment categories.",
                claim_type="quantity",
                status="proposed",
                confidence=0.58,
                core=True,
                edges=[evidence(SRC_MWS_WIRE)],
                first_seen=T["s2"],
                last_evaluated=T["s2"],
            ),
        ],
        source_ids=[SRC_MWS_WIRE],
        topics=["business", "politics"],
        locations=["XB"],
        entities=LICENSING_ENTITIES,
        features=LICENSING_FEATURES,
        last_change_type="added",
    )
    return {
        "step": 2,
        "name": "developing",
        "summary": (
            "More sources arrive and the core claims are still unverified, so the event "
            "moves to developing. A second event enters the feed in the same batch."
        ),
        "events": [advisory, licensing],
        "corrections": [],
        "expected_change_types": {
            EVT_ADVISORY: "modified",
            EVT_LICENSING: "added",
        },
    }


def step_03_confirmed() -> dict[str, Any]:
    """Rule R2 fires: two sources in distinct independence groups, both tier A or B.

    Valdenia Public Broadcasting (tier A, group ``valdenia-public-broadcasting``) and The
    Kestrel Chronicle (tier B, group ``kestrel-chronicle``). The Openwire aggregator is
    still attached and still contributes nothing to verification.
    """
    advisory = event(
        event_id=EVT_ADVISORY,
        version=3,
        headline=ADVISORY_HEADLINE,
        summary=(
            "The Kestrel Islands Port Authority issued a coastal wave advisory for three "
            "port districts after an offshore earthquake west of the Kestrel Basin, and "
            "suspended container operations at the Northgate terminal pending review."
        ),
        slug=ADVISORY_SLUG,
        status="confirmed",
        first_seen=T["s1"],
        last_updated=T["s3"],
        step=3,
        claims=[
            claim(
                claim_id=CLM_QUAKE,
                text=(
                    "The Valdenian Geological Institute recorded an offshore earthquake "
                    "west of the Kestrel Basin."
                ),
                claim_type="occurrence",
                status="verified",
                confidence=0.96,
                core=True,
                edges=[
                    evidence(
                        SRC_VPB_QUAKE,
                        quote=(
                            "The Valdenian Geological Institute said it recorded an "
                            "offshore earthquake west of the Kestrel Basin shortly "
                            "before 13:40 UTC."
                        ),
                    ),
                    evidence(SRC_KC_ADVISORY),
                    evidence(SRC_OPENWIRE_ROUNDUP),
                ],
                first_seen=T["s1"],
                last_evaluated=T["s3"],
            ),
            claim(
                claim_id=CLM_MAGNITUDE,
                text="The institute placed the offshore earthquake at magnitude 6.4.",
                claim_type="quantity",
                status="verified",
                confidence=0.92,
                core=True,
                # Verification comes from the VPB bulletin plus the Kestrel Chronicle report:
                # two distinct independence groups, tiers A and B, which is R2. The Openwire
                # roundup is on the edge list as well and contributes nothing to it -- tier D
                # satisfies no rule at any count. That is the distinction this step exists to
                # draw, and it only holds if the confirmation is carried by the other two: a
                # claim marked `verified` on the aggregator's strength would assert exactly
                # the thing the step is meant to deny.
                edges=[
                    evidence(SRC_VPB_QUAKE),
                    evidence(SRC_KC_ADVISORY),
                    evidence(SRC_OPENWIRE_ROUNDUP),
                ],
                first_seen=T["s2"],
                last_evaluated=T["s3"],
            ),
            claim(
                claim_id=CLM_PORT_SUSPENSION,
                text=(
                    "The Kestrel Islands Port Authority suspended container operations at "
                    "the Northgate terminal."
                ),
                claim_type="organizational_action",
                status="proposed",
                confidence=0.70,
                core=False,
                edges=[evidence(SRC_KC_ADVISORY)],
                first_seen=T["s3"],
                last_evaluated=T["s3"],
            ),
        ],
        source_ids=[SRC_VPB_QUAKE, SRC_KC_ADVISORY, SRC_OPENWIRE_ROUNDUP],
        topics=ADVISORY_TOPICS,
        locations=ADVISORY_LOCATIONS,
        entities=ADVISORY_ENTITIES,
        features=ADVISORY_FEATURES,
        last_change_type="confirmed",
    )
    return {
        "step": 3,
        "name": "confirmed",
        "summary": (
            "Two sources in distinct independence groups, both tier A/B, corroborate the "
            "core claims. Rule R2 is satisfied and the event reaches confirmed."
        ),
        "events": [advisory],
        "corrections": [],
        "expected_change_types": {EVT_ADVISORY: "confirmed"},
    }


def step_04_corrected() -> dict[str, Any]:
    """A quantity claim is corrected, 43 -> 51, and the previous value is preserved.

    The correction record is what makes the change findable without walking Git history,
    and it is why ``corrected`` maps to the ``!`` commit symbol: a consumer that acted on
    43 needs to notice, and ``~`` would let it scroll past (BUILD_PLAN §2.5).

    The step also introduces the tier-C analysis that disagrees with the ministry on a
    different quantity. That edge is a ``contradicts`` stance on a non-core claim, so the
    disagreement is recorded in full without holding the event out of confirmation.
    """
    licensing = event(
        event_id=EVT_LICENSING,
        version=2,
        headline=LICENSING_HEADLINE,
        summary=(
            "The Meridian Ministry of Trade published a revised controlled-equipment "
            "export schedule covering 51 equipment categories, expanding licensing "
            "requirements for precision machining equipment from 1 August 2026."
        ),
        slug="meridia-export-licensing-revision",
        status="developing",
        first_seen=T["s2"],
        last_updated=T["s4"],
        step=4,
        claims=[
            claim(
                claim_id=CLM_SCHEDULE_REVISED,
                text=(
                    "The Meridian Ministry of Trade revised its controlled-equipment "
                    "export schedule."
                ),
                claim_type="policy_change",
                status="corroborated",
                confidence=0.78,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_WIRE,
                        quote=(
                            "The Meridian Ministry of Trade published a revised "
                            "controlled-equipment export schedule on Sunday."
                        ),
                    ),
                    evidence(SRC_MWS_SCHEDULE),
                ],
                first_seen=T["s2"],
                last_evaluated=T["s4"],
            ),
            claim(
                claim_id=CLM_CATEGORY_COUNT,
                text="The revised schedule covers 51 equipment categories.",
                claim_type="quantity",
                status="proposed",
                confidence=0.74,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_SCHEDULE,
                        quote=(
                            "The revised controlled-equipment schedule covers 51 "
                            "equipment categories."
                        ),
                    )
                ],
                first_seen=T["s2"],
                last_evaluated=T["s4"],
            ),
            claim(
                claim_id=CLM_EXPORTER_COUNT,
                text=(
                    "Approximately 900 Meridian exporters hold licences affected by the "
                    "revision."
                ),
                claim_type="quantity",
                status="proposed",
                confidence=0.45,
                core=False,
                edges=[
                    evidence(SRC_MWS_SCHEDULE),
                    evidence(
                        SRC_TSW_ANALYSIS,
                        stance="contradicts",
                        quote=(
                            "Adding secondary and transhipment endorsements brings the "
                            "number to roughly 1,200 firms."
                        ),
                    ),
                ],
                first_seen=T["s4"],
                last_evaluated=T["s4"],
            ),
        ],
        source_ids=[SRC_MWS_WIRE, SRC_MWS_SCHEDULE, SRC_TSW_ANALYSIS],
        topics=["business", "politics"],
        locations=["XB"],
        entities=LICENSING_ENTITIES,
        features=LICENSING_FEATURES,
        last_change_type="corrected",
    )
    duplicate = event(
        event_id=EVT_DUPLICATE,
        version=1,
        headline="Meridia updates controlled equipment schedule",
        summary=(
            "A syndicated report described an update to Meridia's list of equipment "
            "categories requiring an export licence."
        ),
        slug="meridia-controlled-equipment-schedule",
        status="signal",
        first_seen=T["s4"],
        last_updated=T["s4"],
        step=4,
        claims=[
            claim(
                claim_id=CLM_DUPLICATE_SCHEDULE,
                text=(
                    "Meridia updated the list of equipment categories requiring an export "
                    "licence."
                ),
                claim_type="policy_change",
                status="proposed",
                confidence=0.52,
                core=True,
                edges=[evidence(SRC_CNS_SYNDICATED)],
                first_seen=T["s4"],
                last_evaluated=T["s4"],
            )
        ],
        source_ids=[SRC_CNS_SYNDICATED],
        topics=["business", "politics"],
        locations=["XB"],
        entities=[ENT_MERIDIA, ENT_MINISTRY],
        features=DUPLICATE_FEATURES,
        last_change_type="added",
    )
    correction = {
        "claim_id": CLM_CATEGORY_COUNT,
        "corrected_value": "The revised schedule covers 51 equipment categories.",
        "correction_type": "quantity",
        "data_status": "fixture",
        "event_id": EVT_LICENSING,
        "evidence_urls": [_DOCUMENT_BY_ID[SRC_MWS_SCHEDULE]["url"]],
        "id": COR_CATEGORY_COUNT,
        "previous_value": "The revised schedule covers 43 equipment categories.",
        "published_at": T["s4"],
        "reason": (
            "The ministry notice published after the initial wire report gives 51 "
            "categories. The wire report's figure of 43 omitted the multi-axis machining "
            "categories added in the same revision."
        ),
        "schema_version": SCHEMA_VERSION,
    }
    return {
        "step": 4,
        "name": "corrected",
        "summary": (
            "A quantity claim is corrected from 43 to 51 equipment categories. The "
            "previous value is preserved in a correction record, and the batch carries "
            "the bang symbol. A near-duplicate cluster of the same development also "
            "enters the feed."
        ),
        "events": [licensing, duplicate],
        "corrections": [correction],
        "expected_change_types": {
            EVT_LICENSING: "corrected",
            EVT_DUPLICATE: "added",
        },
    }


def step_05_retracted() -> dict[str, Any]:
    """The event is withdrawn: official primary and direct evidence both contradict it.

    The institute's own bulletin revises the magnitude down, and the Northgate tide gauge
    shows no wave arrival. Both new edges carry ``contradicts``, both core claims move to
    ``retracted``, and the event follows -- confirmed -> retracted, which is legal and
    terminal (BUILD_PLAN §2.6).

    The file is not deleted. Retraction is a status, not a deletion (ADR-0008), and the
    supporting edges stay in place: the record of what was believed, and on what evidence,
    is the point of keeping history.
    """
    advisory = event(
        event_id=EVT_ADVISORY,
        version=4,
        headline=ADVISORY_HEADLINE,
        summary=(
            "The Kestrel Islands Port Authority withdrew its coastal wave advisory after "
            "the Valdenian Geological Institute revised the offshore earthquake to "
            "magnitude 5.2 at greater depth. Tide gauge records show no wave arrival."
        ),
        slug=ADVISORY_SLUG,
        status="retracted",
        first_seen=T["s1"],
        last_updated=T["s5"],
        step=5,
        claims=[
            claim(
                claim_id=CLM_QUAKE,
                text=(
                    "The Valdenian Geological Institute recorded an offshore earthquake "
                    "west of the Kestrel Basin."
                ),
                claim_type="occurrence",
                status="retracted",
                confidence=0.0,
                core=True,
                edges=[
                    evidence(
                        SRC_VPB_QUAKE,
                        quote=(
                            "The Valdenian Geological Institute said it recorded an "
                            "offshore earthquake west of the Kestrel Basin shortly "
                            "before 13:40 UTC."
                        ),
                    ),
                    evidence(SRC_KC_ADVISORY),
                    evidence(SRC_OPENWIRE_ROUNDUP),
                ],
                first_seen=T["s1"],
                last_evaluated=T["s5"],
            ),
            claim(
                claim_id=CLM_MAGNITUDE,
                text="The institute placed the offshore earthquake at magnitude 6.4.",
                claim_type="quantity",
                status="retracted",
                confidence=0.0,
                core=True,
                edges=[
                    evidence(SRC_KC_ADVISORY),
                    evidence(SRC_OPENWIRE_ROUNDUP),
                    evidence(
                        SRC_VPB_BULLETIN,
                        stance="contradicts",
                        quote=(
                            "Reprocessing of regional station data revises the 19 July "
                            "offshore event to magnitude 5.2."
                        ),
                    ),
                ],
                first_seen=T["s2"],
                last_evaluated=T["s5"],
            ),
            claim(
                claim_id=CLM_PORT_SUSPENSION,
                text=(
                    "The Kestrel Islands Port Authority suspended container operations at "
                    "the Northgate terminal."
                ),
                claim_type="organizational_action",
                status="proposed",
                confidence=0.70,
                core=False,
                edges=[
                    evidence(SRC_KC_ADVISORY),
                    evidence(SRC_KC_TIDE_GAUGE, stance="contradicts"),
                ],
                first_seen=T["s3"],
                last_evaluated=T["s5"],
            ),
        ],
        source_ids=[
            SRC_VPB_QUAKE,
            SRC_KC_ADVISORY,
            SRC_VPB_BULLETIN,
            SRC_KC_TIDE_GAUGE,
            SRC_OPENWIRE_ROUNDUP,
        ],
        topics=ADVISORY_TOPICS,
        locations=ADVISORY_LOCATIONS,
        entities=ADVISORY_ENTITIES,
        features=ADVISORY_FEATURES,
        last_change_type="retracted",
        resolution_note=(
            "Withdrawn. Valdenian Geological Institute bulletin 2026-198 revises the event "
            "to magnitude 5.2 at greater depth, and the Northgate tide gauge registered no "
            "wave arrival. The advisory the event described was cancelled."
        ),
    )
    return {
        "step": 5,
        "name": "retracted",
        "summary": (
            "Official primary and direct evidence contradict the core claims; the event "
            "is withdrawn. The file remains and the history is intact -- retraction is a "
            "status, not a deletion."
        ),
        "events": [advisory],
        "corrections": [],
        "expected_change_types": {EVT_ADVISORY: "retracted"},
    }


def step_06_merged() -> dict[str, Any]:
    """Two clusters consolidate, and the independence count does not move.

    The duplicate cluster was built from Continental News Syndicate's copy of the Meridian
    Wire story. Merging it in brings a sixth document onto the event and adds **zero**
    independent sources: the syndicated copy carries independence group
    ``meridian-wire-service``, the same group the wire story is in. Six documents, two
    groups. This is the single case the whole independence model exists for (README line
    416), and it is why ``independent_source_count`` is derived rather than authored.

    In the same batch a Kestrel Chronicle report arrives, which *is* a distinct group and
    tier B, so rule R2 is finally satisfied and the core claims verify. The batch is still
    classified ``merged``: merge precedes confirmation in the classification order because
    the consolidation is the change a reader needs to know about
    (``docs/METHODOLOGY.md`` §10).
    """
    licensing = event(
        event_id=EVT_LICENSING,
        version=3,
        headline=LICENSING_HEADLINE,
        summary=(
            "The Meridian Ministry of Trade published a revised controlled-equipment "
            "export schedule covering 51 equipment categories, expanding licensing "
            "requirements for precision machining equipment from 1 August 2026. Kestrel "
            "Islands transhipment operators expect additional documentation."
        ),
        slug="meridia-export-licensing-revision",
        status="confirmed",
        first_seen=T["s2"],
        last_updated=T["s6"],
        step=6,
        claims=[
            claim(
                claim_id=CLM_SCHEDULE_REVISED,
                text=(
                    "The Meridian Ministry of Trade revised its controlled-equipment "
                    "export schedule."
                ),
                claim_type="policy_change",
                status="verified",
                confidence=0.96,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_WIRE,
                        quote=(
                            "The Meridian Ministry of Trade published a revised "
                            "controlled-equipment export schedule on Sunday."
                        ),
                    ),
                    evidence(SRC_CNS_SYNDICATED),
                    evidence(SRC_MWS_SCHEDULE),
                    evidence(SRC_KC_TRANSHIPMENT),
                ],
                first_seen=T["s2"],
                last_evaluated=T["s6"],
            ),
            claim(
                claim_id=CLM_CATEGORY_COUNT,
                text="The revised schedule covers 51 equipment categories.",
                claim_type="quantity",
                status="verified",
                confidence=0.92,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_SCHEDULE,
                        quote=(
                            "The revised controlled-equipment schedule covers 51 "
                            "equipment categories."
                        ),
                    ),
                    # The Kestrel Chronicle report is what lets this claim verify, and it has
                    # to be here rather than only on the sibling claim. The ministry schedule
                    # is a `press_release`: tier A, but an announcement by an interested party
                    # is evidence of the announcement, not of its content
                    # (`docs/SOURCES.md` §3). On its own it satisfies no rule in ruleset v1 --
                    # not R1 (needs `official_primary`), not R2 (needs two independence
                    # groups), not R3 (needs `direct_evidence`), not R4 (needs a human).
                    # Kestrel Chronicle is tier B in a distinct group, so R2 is satisfied and
                    # `verified` is earned rather than asserted.
                    evidence(
                        SRC_KC_TRANSHIPMENT,
                        quote=(
                            "Operators are reviewing all 51 controlled categories in the "
                            "revised schedule."
                        ),
                    ),
                ],
                first_seen=T["s2"],
                last_evaluated=T["s6"],
            ),
            claim(
                claim_id=CLM_EXPORTER_COUNT,
                text=(
                    "Approximately 900 Meridian exporters hold licences affected by the "
                    "revision."
                ),
                claim_type="quantity",
                status="proposed",
                confidence=0.45,
                core=False,
                edges=[
                    evidence(SRC_MWS_SCHEDULE),
                    evidence(
                        SRC_TSW_ANALYSIS,
                        stance="contradicts",
                        quote=(
                            "Adding secondary and transhipment endorsements brings the "
                            "number to roughly 1,200 firms."
                        ),
                    ),
                ],
                first_seen=T["s4"],
                last_evaluated=T["s6"],
            ),
        ],
        source_ids=[
            SRC_MWS_WIRE,
            SRC_CNS_SYNDICATED,
            SRC_MWS_SCHEDULE,
            SRC_TSW_ANALYSIS,
            SRC_KC_TRANSHIPMENT,
        ],
        topics=["business", "politics"],
        locations=["XB"],
        entities=LICENSING_ENTITIES,
        features=LICENSING_FEATURES,
        last_change_type="merged",
        merged_from=[EVT_DUPLICATE],
    )
    duplicate = event(
        event_id=EVT_DUPLICATE,
        version=2,
        headline="Meridia updates controlled equipment schedule",
        summary=(
            "A syndicated report described an update to Meridia's list of equipment "
            "categories requiring an export licence. The report was a copy of the "
            "Meridian Wire Service story already tracked as a separate event."
        ),
        slug="meridia-controlled-equipment-schedule",
        status="dismissed",
        first_seen=T["s4"],
        last_updated=T["s6"],
        step=6,
        claims=[
            claim(
                claim_id=CLM_DUPLICATE_SCHEDULE,
                text=(
                    "Meridia updated the list of equipment categories requiring an export "
                    "licence."
                ),
                claim_type="policy_change",
                status="proposed",
                confidence=0.52,
                core=True,
                edges=[evidence(SRC_CNS_SYNDICATED)],
                first_seen=T["s4"],
                last_evaluated=T["s6"],
            )
        ],
        source_ids=[SRC_CNS_SYNDICATED],
        topics=["business", "politics"],
        locations=["XB"],
        entities=[ENT_MERIDIA, ENT_MINISTRY],
        features=DUPLICATE_FEATURES,
        last_change_type="superseded",
        superseded_by=EVT_LICENSING,
        resolution_note=(
            f"Merged into {EVT_LICENSING}. This cluster was built from a syndicated copy "
            f"of the same wire report and did not describe a separate development."
        ),
    )
    return {
        "step": 6,
        "name": "merged",
        "summary": (
            "Two clusters consolidate. The winner records merged_from, the loser records "
            "superseded_by, and the independent source count does not move because the "
            "absorbed document was a syndicated copy."
        ),
        "events": [licensing, duplicate],
        "corrections": [],
        "expected_change_types": {
            EVT_LICENSING: "merged",
            EVT_DUPLICATE: "superseded",
        },
    }


def step_07_split() -> dict[str, Any]:
    """One event separates into two, and the parent keeps its identity.

    The licensing event was carrying two developments: the equipment schedule itself, and
    a separate consultation opened alongside it. Splitting mints two new events that did
    not exist before, so their ``first_seen`` is this step -- which is also what determines
    their file path (guide §17.2). The parent is not deleted or superseded; it records
    ``split_into`` and remains resolvable, so a consumer holding the old identifier can
    always follow the chain forward.

    The parent's ``importance`` is deliberately unchanged here. A split that also moved the
    score would make the step untestable: the classification is ordered, ``split`` outranks
    ``rank_changed``, and a reader could not tell which rule produced the answer.
    """
    parent = step_06_merged()["events"][0]
    licensing = {
        **parent,
        "last_change_type": "split",
        "last_updated": T["s7"],
        "provenance": {**parent["provenance"], "build_id": BUILD_IDS[6]},
        "published_at": T["s7"],
        "split_into": sorted([EVT_FIVE_AXIS, EVT_CONSULTATION]),
        "version": 4,
    }
    five_axis = event(
        event_id=EVT_FIVE_AXIS,
        version=1,
        headline="Meridia extends export licensing to five-axis machining centres",
        summary=(
            "The revised Meridian controlled-equipment schedule adds five-axis machining "
            "centres to the categories requiring an export licence, effective 1 August "
            "2026."
        ),
        slug="meridia-five-axis-machining-licensing",
        status="developing",
        first_seen=T["s7"],
        last_updated=T["s7"],
        step=7,
        claims=[
            claim(
                claim_id=CLM_FIVE_AXIS,
                text=(
                    "The revised schedule adds five-axis machining centres to the "
                    "licensed categories."
                ),
                claim_type="policy_change",
                status="corroborated",
                confidence=0.90,
                core=True,
                edges=[
                    evidence(
                        SRC_MWS_SCHEDULE,
                        quote=(
                            "The revised controlled-equipment schedule covers 51 "
                            "equipment categories, including five-axis machining centres."
                        ),
                    ),
                    evidence(SRC_MWS_WIRE),
                ],
                first_seen=T["s7"],
                last_evaluated=T["s7"],
            ),
            claim(
                claim_id=CLM_EFFECTIVE_DATE,
                text="The revised schedule takes effect on 1 August 2026.",
                claim_type="date",
                status="proposed",
                confidence=0.66,
                core=False,
                edges=[evidence(SRC_MWS_SCHEDULE)],
                first_seen=T["s7"],
                last_evaluated=T["s7"],
            ),
        ],
        source_ids=[SRC_MWS_WIRE, SRC_MWS_SCHEDULE],
        topics=["business", "politics"],
        locations=["XB"],
        entities=[ENT_MERIDIA, ENT_MINISTRY, ENT_NORTHWIND],
        features=FIVE_AXIS_FEATURES,
        last_change_type="added",
    )
    consultation = event(
        event_id=EVT_CONSULTATION,
        version=1,
        headline="Meridia opens consultation on dual-use software export controls",
        summary=(
            "Alongside the equipment schedule revision, the Meridian Ministry of Trade "
            "opened a consultation on export controls for dual-use software. Kestrel "
            "Islands transhipment operators are among the respondents."
        ),
        slug="meridia-dual-use-software-consultation",
        # `confirmed`, not `developing`: the sole core claim is that the consultation was
        # opened, and two independent tier-A/B outlets report it, which is R2. A split child
        # inherits whatever its evidence already established -- separation is a change of
        # scope, not a reset of confidence. The consultation's *outcome* is unsettled, but no
        # claim here asserts an outcome, and an event may not be held below the status its
        # own evidence supports merely because the story is not over.
        status="confirmed",
        first_seen=T["s7"],
        last_updated=T["s7"],
        step=7,
        claims=[
            claim(
                claim_id=CLM_CONSULTATION,
                text=(
                    "The Meridian Ministry of Trade opened a consultation on dual-use "
                    "software export controls."
                ),
                claim_type="policy_change",
                status="verified",
                confidence=0.82,
                core=True,
                edges=[evidence(SRC_MWS_WIRE), evidence(SRC_KC_TRANSHIPMENT)],
                first_seen=T["s7"],
                last_evaluated=T["s7"],
            )
        ],
        source_ids=[SRC_MWS_WIRE, SRC_KC_TRANSHIPMENT],
        topics=["politics", "technology"],
        locations=["XB"],
        entities=[ENT_MERIDIA, ENT_MINISTRY, ENT_CALDER],
        features=CONSULTATION_FEATURES,
        last_change_type="added",
    )
    return {
        "step": 7,
        "name": "split",
        "summary": (
            "One event separates into two. The parent records split_into and keeps its "
            "identity; the two children are new records whose first_seen is this step."
        ),
        "events": [licensing, five_axis, consultation],
        "corrections": [],
        "expected_change_types": {
            EVT_LICENSING: "split",
            EVT_FIVE_AXIS: "added",
            EVT_CONSULTATION: "added",
        },
    }


def step_08_rank_changed() -> dict[str, Any]:
    """Importance moves past the 0.01 threshold with nothing else material changed.

    ``persistence`` rises as the development keeps producing coverage. No claim, source,
    headline or summary moves, so the classification falls through to ``rank_changed`` --
    and the fact that the *only* thing in the diff is a score is what makes the threshold
    worth having (``docs/RANKING.md``). Below 0.01 the event would not be rewritten at all.
    """
    previous = step_07_split()["events"][1]
    features = {**FIVE_AXIS_FEATURES, "persistence": 0.85}
    confidence = previous["confidence"]
    hints = {**features, "duplication_ratio": previous["ranking_hints"]["duplication_ratio"]}
    five_axis = {
        **previous,
        "importance": importance_of(hints, confidence),
        "last_change_type": "rank_changed",
        "last_updated": T["s8"],
        "provenance": {**previous["provenance"], "build_id": BUILD_IDS[7]},
        "published_at": T["s8"],
        "ranking_hints": hints,
        "version": 2,
    }
    moved = round(abs(five_axis["importance"] - previous["importance"]), 3)
    if moved < 0.01:
        raise ValueError(
            f"scenario 08 must move importance by at least 0.01; it moved {moved}"
        )
    return {
        "step": 8,
        "name": "rank_changed",
        "summary": (
            f"Stored importance moves by {moved:.3f}, past the 0.01 threshold, with no "
            f"other material change. Only the score and the fields that record the change "
            f"appear in the diff."
        ),
        "events": [five_axis],
        "corrections": [],
        "expected_change_types": {EVT_FIVE_AXIS: "rank_changed"},
    }


# -- the window, restated ----------------------------------------------------------------
#
# The same policy as ``gitnews.publisher.render.ActiveWindow``, written out here rather than
# imported, for the reason GLOBAL_WEIGHTS is: a scenario's declaration of what a step means
# has to be independent of the code that will be asked the same question. If the two ever
# disagree, that disagreement is a finding.

WINDOW_RECENT_HOURS: Final = 72
WINDOW_EXTENDED_HOURS: Final = 14 * 24
WINDOW_EXTENDED_STATUSES: Final = ("developing", "disputed")


def _inside_window(record: dict[str, Any], build_time: str) -> bool:
    age = hours_between(record["last_updated"], build_time)
    if age <= WINDOW_RECENT_HOURS:
        return True
    return record["status"] in WINDOW_EXTENDED_STATUSES and age <= WINDOW_EXTENDED_HOURS


def _state_after_step_08() -> dict[str, dict[str, Any]]:
    """Every event at its step-08 version, by id -- the state steps 9 and 10 begin from."""
    latest: dict[str, dict[str, Any]] = {}
    for make_step in (
        step_01_added,
        step_02_developing,
        step_03_confirmed,
        step_04_corrected,
        step_05_retracted,
        step_06_merged,
        step_07_split,
        step_08_rank_changed,
    ):
        for record in make_step()["events"]:
            latest[record["id"]] = record
    return latest


def step_09_removed() -> dict[str, Any]:
    """Three days pass and nothing happens. Four events leave the feed anyway.

    The batch writes no event state at all: ``removed`` is a statement about the *window*,
    not about the events, so their files and their histories must not be touched (guide
    §17.2). What changes is ``latest.*``, which stops listing them, and the manifest, which
    records the exit. The commit subject carries ``-4`` and nothing else -- the only batch in
    the timeline whose entire content is a disappearance.

    ``EVT_FIVE_AXIS`` stays because it is still ``developing``, and the window extends to 14
    days for unsettled events. That asymmetry is the rule worth demonstrating: a story does
    not fall out of the feed because it got old, it falls out because it got old *and*
    settled.
    """
    settled = _state_after_step_08()
    removed = sorted(
        event_id
        for event_id, record in settled.items()
        if not _inside_window(record, T["s9"])
    )
    if removed != sorted([EVT_ADVISORY, EVT_LICENSING, EVT_DUPLICATE, EVT_CONSULTATION]):
        raise ValueError(
            f"scenario 09 must eject exactly the four settled events; it ejects {removed}"
        )
    if not _inside_window(settled[EVT_FIVE_AXIS], T["s9"]):
        raise ValueError(
            "scenario 09 must keep the developing event; the 14-day extension is the "
            "distinction the step exists to make"
        )
    return {
        "step": 9,
        "name": "removed",
        "summary": (
            "Three days later the four settled events have aged past the 72-hour window "
            "and stop being listed. No event file is rewritten: removal is a property of "
            "the window, not of the event. The one developing event stays, under the "
            "14-day extension."
        ),
        "events": [],
        "corrections": [],
        "removed": removed,
        "expected_change_types": {},
    }


def step_10_metadata_only() -> dict[str, Any]:
    """A slug is rewritten. Nothing a consumer would act on has changed.

    The one change class that publishes bytes and projects onto *no* commit symbol
    (BUILD_PLAN §2.5). The subject reads ``news: 2026-07-22T20:00Z`` with nothing after it,
    which is the honest rendering: something was published, and none of it was material.

    ``last_updated`` deliberately does not move. A slug correction is not an update to the
    story, and treating it as one would push the event's freshness up and its position in
    every ranking with it -- a metadata edit that reordered the feed would be precisely the
    ranking churn the ``metadata_only`` class exists to keep out of the diff.
    """
    previous = _state_after_step_08()[EVT_FIVE_AXIS]
    five_axis = {
        **previous,
        "last_change_type": "metadata_only",
        "provenance": {**previous["provenance"], "build_id": BUILD_IDS[9]},
        "published_at": T["s10"],
        "slug": "meridia-five-axis-machining-centre-licensing",
        "version": 3,
    }
    material = ("headline", "summary", "status", "claims", "sources", "confidence",
                "importance", "topics", "locations", "entities", "last_updated")
    moved = [field for field in material if five_axis[field] != previous[field]]
    if moved:
        raise ValueError(
            f"scenario 10 must change nothing material; it moved {moved}"
        )
    if five_axis["slug"] == previous["slug"]:
        raise ValueError("scenario 10 must actually rewrite the slug")
    return {
        "step": 10,
        "name": "metadata_only",
        "summary": (
            "The slug is normalised to match the headline. No claim, source, score or "
            "status moves, so the batch is published under a commit subject carrying no "
            "symbol at all."
        ),
        "events": [five_axis],
        "corrections": [],
        "expected_change_types": {EVT_FIVE_AXIS: "metadata_only"},
    }


STEPS: Final = (
    step_01_added,
    step_02_developing,
    step_03_confirmed,
    step_04_corrected,
    step_05_retracted,
    step_06_merged,
    step_07_split,
    step_08_rank_changed,
    step_09_removed,
    step_10_metadata_only,
)


# ---------------------------------------------------------------------------------------
# Emit.
# ---------------------------------------------------------------------------------------


def build() -> dict[Path, Any]:
    """Return every corpus file as ``relative path -> JSON-serializable object``."""
    files: dict[Path, Any] = {
        Path("registry/publishers.json"): {
            "data_status": "fixture",
            "generated_at": REGISTRY_GENERATED_AT,
            "publishers": sorted(PUBLISHERS, key=lambda p: p["id"]),
            "schema_version": SCHEMA_VERSION,
        }
    }

    for index, document in enumerate(
        sorted(SOURCE_DOCUMENTS, key=lambda d: d["id"]), start=1
    ):
        files[Path(f"source_documents/{index:02d}_{document['id']}.json")] = document

    # The base corpus is the state every event has reached at the end of the timeline.
    # Loading fixtures/ standalone therefore gives a store that is consistent with itself:
    # split_into, merged_from and superseded_by all resolve within the five files.
    latest: dict[str, Any] = {}
    for make_step in STEPS:
        for record in make_step()["events"]:
            latest[record["id"]] = record
    for event_id in sorted(latest):
        files[Path(f"events/{event_id}.json")] = latest[event_id]

    corrections = [c for make_step in STEPS for c in make_step()["corrections"]]
    for correction in sorted(
        corrections, key=lambda c: (c["published_at"], c["id"])
    ):
        files[Path(f"corrections/{correction['id']}.json")] = correction

    for make_step in STEPS:
        step = make_step()
        files[Path(f"scenarios/{step['step']:02d}_{step['name']}.json")] = {
            "build_id": BUILD_IDS[step["step"] - 1],
            "corrections": step["corrections"],
            "data_status": "fixture",
            "events": step["events"],
            "expected_change_types": step["expected_change_types"],
            "name": step["name"],
            "published_at": T[f"s{step['step']}"],
            "removed": step.get("removed", []),
            "schema_version": SCHEMA_VERSION,
            "step": step["step"],
            "summary": step["summary"],
        }
    return files


def main(root: Path = FIXTURE_ROOT) -> int:
    if normalize_text(WIRE_BODY) != normalize_text(SYNDICATED_BODY):
        raise SystemExit(
            "the syndicated copy must fold onto the same fingerprint as the wire story; "
            "it no longer does, so the independence-count demonstration is broken"
        )
    written = 0
    for relative, payload in build().items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(canonical_json(payload), encoding="utf-8", newline="\n")
        written += 1
    print(f"wrote {written} fixture files to {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
