"""Shared helpers for the CLI unit tests. Contains no tests itself.

The ledger these tests run against is **written byte by byte here**, not produced by
:mod:`gitnews.publisher`. That is the point of the whole suite: the CLI's contract is "given
these bytes in this layout, report this", and a test that generated its input with the
producer would be asserting that the two halves of one build agree rather than that the
consumer reads the published format correctly. It also keeps this suite standing when a
module written in parallel is mid-edit -- a CLI test that fails because the ranking weights
moved is a test reporting on the wrong thing.

Every record is schema-valid and every entity is from the pinned fixture world (BUILD_PLAN
2.10): invented countries under ISO 3166-1 user-assigned codes, RFC 2606 reserved domains,
and ``data_status: fixture`` on everything.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

BUILD_TIME = "2026-07-19T19:00:00Z"

# Hand-assigned ids so golden-ish assertions stay stable (BUILD_PLAN 2.1).
EVT_QUAKE = "evt_01K0A2Z6RMTH7N4J9W8G5A2T01"
EVT_TRADE = "evt_01K0A2Z6RMTH7N4J9W8G5A2T02"
EVT_GRID = "evt_01K0A2Z6RMTH7N4J9W8G5A2T03"
CLM_QUAKE = "clm_01K0A2Z6RMTH7N4J9W8G5A2C01"
SRC_QUAKE = "src_01K0A2Z6RMTH7N4J9W8G5A2V01"
SRC_TRADE = "src_01K0A2Z6RMTH7N4J9W8G5A2V02"
SRC_GRID = "src_01K0A2Z6RMTH7N4J9W8G5A2V03"
PUB_VPB = "pub_01K0A2Z6RMTH7N4J9W8G5A2W01"
PUB_MWS = "pub_01K0A2Z6RMTH7N4J9W8G5A2W02"
COR_TRADE = "cor_01K0A2Z6RMTH7N4J9W8G5A2X01"
BLD_ONE = "bld_01K0A2Z6RMTH7N4J9W8G5A2Y01"
BLD_TWO = "bld_01K0A2Z6RMTH7N4J9W8G5A2Y02"
UPD_ONE = "upd_01K0A2Z6RMTH7N4J9W8G5A2Y01"
UPD_TWO = "upd_01K0A2Z6RMTH7N4J9W8G5A2Y02"

SCHEMA_VERSION = "0.1.0"

#: The eleven manifest arrays, in the order the update schema declares them.
BUCKETS = (
    "added",
    "modified",
    "confirmed",
    "corrected",
    "superseded",
    "merged",
    "split",
    "retracted",
    "rank_changed",
    "metadata_only",
    "removed",
)


def _provenance(build_id: str) -> dict[str, Any]:
    return {
        "build_id": build_id,
        "code_version": "0.1.0",
        "ruleset_version": "v1",
        "schema_version": SCHEMA_VERSION,
    }


def event(
    event_id: str,
    *,
    headline: str,
    summary: str,
    status: str,
    topics: list[str],
    locations: list[str],
    first_seen: str,
    last_updated: str,
    importance: float,
    confidence: float,
    version: int,
    last_change_type: str,
    build_id: str = BLD_ONE,
    claims: list[dict[str, Any]] | None = None,
    sources: list[dict[str, Any]] | None = None,
    entities: list[dict[str, Any]] | None = None,
    slug: str | None = None,
) -> dict[str, Any]:
    """One schema-valid event record.

    Arrays default to empty rather than to plausible content: the event schema permits it
    (``claims`` "may be empty" -- a signal can exist before extraction), and a test asserting
    on rendering wants exactly the fields it named and nothing it has to remember.
    """
    record: dict[str, Any] = {
        "claims": claims or [],
        "confidence": confidence,
        "data_status": "fixture",
        "entities": entities or [],
        "first_seen": first_seen,
        "headline": headline,
        "id": event_id,
        "importance": importance,
        "independent_source_count": len({s["independence_group"] for s in (sources or [])}),
        "last_change_type": last_change_type,
        "last_updated": last_updated,
        "locations": locations,
        "provenance": _provenance(build_id),
        "published_at": last_updated,
        "schema_version": SCHEMA_VERSION,
        "sources": sources or [],
        "status": status,
        "summary": summary,
        "topics": topics,
        "version": version,
    }
    if slug:
        record["slug"] = slug
    return record


def source(
    source_id: str,
    *,
    publisher_id: str = PUB_VPB,
    publisher_name: str = "Valdenia Public Broadcasting",
    tier: str = "A",
    group: str = "valdenia-public-broadcasting",
    title: str = "Offshore earthquake recorded west of the Kestrel Basin",
    url: str = "https://vpb.example/news/2026/07/19/kestrel-basin",
) -> dict[str, Any]:
    """One embedded source document.

    ``sources`` is required non-empty by the event schema -- an event with no evidence is not
    publishable -- so every event built here carries at least one.
    """
    return {
        "content_hash": "sha256:" + "a" * 64,
        "id": source_id,
        "independence_group": group,
        "language": "en",
        "published_at": "2026-07-19T13:52:00Z",
        "publisher_id": publisher_id,
        "publisher_name": publisher_name,
        "reliability_tier": tier,
        "retrieved_at": "2026-07-19T14:04:12Z",
        "source_type": "primary_reporting",
        "title": title,
        "url": url,
    }


def claim(claim_id: str, *, text: str, source_id: str) -> dict[str, Any]:
    return {
        "claim_type": "occurrence",
        "confidence": 0.9,
        "core": True,
        "evidence": [
            {
                "source_id": source_id,
                "span_hash": "sha256-16:385be261fc5584a2",
                "stance": "supports",
            }
        ],
        "extractor_version": "claims-0.1.0",
        "first_seen": "2026-07-19T14:05:00Z",
        "human_reviewed": False,
        "id": claim_id,
        "last_evaluated": "2026-07-19T17:05:00Z",
        "ruleset_version": "v1",
        "status": "verified",
        "text": text,
    }


def events() -> list[dict[str, Any]]:
    """The three events the CLI suite reads.

    Chosen to span what the renderers branch on: a retracted event with claims and sources,
    a plain developing one, and a confirmed one carrying a different topic so topic filters
    have something to exclude.
    """
    quake_source = source(SRC_QUAKE)
    trade_source = source(
        SRC_TRADE,
        publisher_id=PUB_MWS,
        publisher_name="Meridian Wire Service",
        group="meridian-wire-service",
        title="Ministry revises controlled equipment schedule",
        url="https://mws.example/wire/2026/07/19/schedule",
    )
    grid_source = source(
        SRC_GRID,
        publisher_id=PUB_MWS,
        publisher_name="Meridian Wire Service",
        group="meridian-wire-service",
        title="Grid fault halts production at Northwind Meridian plant",
        url="https://mws.example/wire/2026/07/19/northwind-grid-fault",
    )
    return [
        event(
            EVT_QUAKE,
            headline="Kestrel Islands port authority issues coastal wave advisory",
            summary="The Kestrel Islands Port Authority issued a coastal wave advisory after "
            "an offshore earthquake west of the Kestrel Basin.",
            status="retracted",
            topics=["science", "world"],
            locations=["XA", "XC"],
            first_seen="2026-07-19T14:05:00Z",
            last_updated="2026-07-19T17:05:00Z",
            importance=0.19,
            confidence=0.9,
            version=4,
            last_change_type="retracted",
            claims=[
                claim(
                    CLM_QUAKE,
                    text="The Valdenian Geological Institute recorded an offshore earthquake.",
                    source_id=SRC_QUAKE,
                )
            ],
            sources=[quake_source],
            entities=[
                {"id": "geo-xc", "name": "Kestrel Islands", "type": "country"},
                {
                    "id": "org-kestrel-port-authority",
                    "name": "Kestrel Port Authority",
                    "type": "organization",
                },
            ],
            slug="kestrel-coastal-wave-advisory",
        ),
        event(
            EVT_TRADE,
            headline="Meridian Ministry of Trade revises export licensing",
            summary="The Meridian Ministry of Trade revised the controlled equipment schedule "
            "for precision machining equipment.",
            status="confirmed",
            topics=["business", "politics"],
            locations=["XB"],
            first_seen="2026-07-19T15:10:00Z",
            last_updated="2026-07-19T18:15:00Z",
            importance=0.454,
            confidence=0.934,
            version=3,
            last_change_type="confirmed",
            build_id=BLD_TWO,
            sources=[trade_source],
            entities=[
                {
                    "id": "org-meridian-ministry-of-trade",
                    "name": "Meridian Ministry of Trade",
                    "type": "organization",
                }
            ],
            slug="meridia-export-licensing",
        ),
        event(
            EVT_GRID,
            headline="Northwind Semiconductor reports a grid fault at its Meridian plant",
            summary="Northwind Semiconductor reported a grid fault interrupting production at "
            "its Meridian fabrication plant.",
            status="developing",
            topics=["business", "technology"],
            locations=["XB"],
            first_seen="2026-07-19T16:30:00Z",
            last_updated="2026-07-19T18:40:00Z",
            importance=0.372,
            confidence=0.61,
            version=1,
            last_change_type="added",
            build_id=BLD_TWO,
            sources=[grid_source],
            entities=[
                {
                    "id": "org-northwind-semiconductor",
                    "name": "Northwind Semiconductor",
                    "type": "organization",
                }
            ],
        ),
    ]


def summary_of(record: dict[str, Any], path: str) -> dict[str, Any]:
    """The published EventSummary projection (BUILD_PLAN 2.9): exactly fourteen fields."""
    return {
        "confidence": record["confidence"],
        "first_seen": record["first_seen"],
        "headline": record["headline"],
        "id": record["id"],
        "importance": record["importance"],
        "independent_source_count": record["independent_source_count"],
        "last_change_type": record["last_change_type"],
        "last_updated": record["last_updated"],
        "locations": record["locations"],
        "path": path,
        "status": record["status"],
        "summary": record["summary"],
        "topics": record["topics"],
        "version": record["version"],
    }


def event_path(record: dict[str, Any]) -> str:
    seen = record["first_seen"]
    return f"events/{seen[0:4]}/{seen[5:7]}/{seen[8:10]}/{seen[11:13]}/{record['id']}.json"


def manifest(
    update_id: str,
    build_id: str,
    published_at: str,
    *,
    base_commit: str | None = None,
    **buckets: list[str],
) -> dict[str, Any]:
    """An update manifest with all eleven arrays present and counts that agree."""
    record: dict[str, Any] = {
        "base_commit": base_commit,
        "build_id": build_id,
        "commit": None,
        "data_status": "fixture",
        "id": update_id,
        "published_at": published_at,
        "schema_version": SCHEMA_VERSION,
    }
    for bucket in BUCKETS:
        record[bucket] = list(buckets.get(bucket, []))
    record["counts"] = {bucket: len(record[bucket]) for bucket in BUCKETS}
    return record


def registry() -> dict[str, Any]:
    return {
        "data_status": "fixture",
        "generated_at": BUILD_TIME,
        "publishers": [
            {
                "access_method": "rss",
                "country": "XA",
                "homepage": "https://vpb.example/",
                "id": PUB_VPB,
                "independence_group": "valdenia-public-broadcasting",
                "last_policy_review": "2026-07-01T00:00:00Z",
                "name": "Valdenia Public Broadcasting",
                "ownership_group": "valdenia-public-broadcasting",
                "reliability_tier": "A",
            },
            {
                "access_method": "api",
                "country": "XB",
                "homepage": "https://mws.example/",
                "id": PUB_MWS,
                "independence_group": "meridian-wire-service",
                "last_policy_review": "2026-07-01T00:00:00Z",
                "name": "Meridian Wire Service",
                "ownership_group": "meridian-wire-service",
                "reliability_tier": "A",
            },
        ],
        "schema_version": SCHEMA_VERSION,
    }


def correction() -> dict[str, Any]:
    return {
        "corrected_value": "The revised schedule covers 51 equipment categories.",
        "correction_type": "quantity",
        "data_status": "fixture",
        "event_id": EVT_TRADE,
        "evidence_urls": ["https://mws.example/wire/2026/07/19/schedule"],
        "id": COR_TRADE,
        "previous_value": "The revised schedule covers 43 equipment categories.",
        "published_at": "2026-07-19T16:35:00Z",
        "reason": "The ministry notice gives 51 categories; the wire report omitted the "
        "multi-axis machining categories.",
        "schema_version": SCHEMA_VERSION,
    }


BANNER = (
    "<!-- data_status: fixture -- SYNTHETIC DATA, NOT NEWS. -->\n\n"
    "> ## SYNTHETIC DATA — THIS IS NOT NEWS\n\n---\n\n"
)


def _dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _dump_lines(path: Path, rows: list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def _git(repo: Path, *args: str) -> None:
    """Run git with the developer's configuration held off.

    Same discipline as the publisher's transaction: identity, dates and line-ending policy are
    all read from config files that must not influence a test result.
    """
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "GIT News Publisher",
        "GIT_AUTHOR_EMAIL": "publisher@example.invalid",
        "GIT_COMMITTER_NAME": "GIT News Publisher",
        "GIT_COMMITTER_EMAIL": "publisher@example.invalid",
        "GIT_AUTHOR_DATE": "1784487600 +0000",
        "GIT_COMMITTER_DATE": "1784487600 +0000",
        "TZ": "UTC",
        "LC_ALL": "C",
        "LANG": "C",
    }
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
        cwd=str(repo),
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def build_ledger(root: Path, *, git: bool = True) -> Path:
    """Write a complete, schema-valid published ledger at ``root``.

    Committed in two batches when ``git`` is set, so ``history`` has more than one version to
    show and ``--commits A..B`` has a range to resolve. The second batch rewrites the trade
    event, which is what makes its history two entries long.
    """
    root.mkdir(parents=True, exist_ok=True)
    all_events = events()
    quake, trade, grid = all_events

    if git:
        _git(root, "init", "-q", "-b", "main")

    # -- batch one: the quake event and the first state of the trade event ---------------
    first_trade = dict(trade)
    first_trade["last_change_type"] = "added"
    first_trade["status"] = "developing"
    first_trade["version"] = 1
    first_trade["last_updated"] = "2026-07-19T15:10:00Z"

    _dump(root / event_path(quake), quake)
    _dump(root / event_path(first_trade), first_trade)
    _dump_lines(
        root / "updates/2026/07/19/1510.jsonl",
        [
            manifest(
                UPD_ONE,
                BLD_ONE,
                "2026-07-19T15:10:00Z",
                added=[EVT_QUAKE, EVT_TRADE],
            )
        ],
    )
    _write_feed(root, [(quake, event_path(quake)), (first_trade, event_path(first_trade))], BLD_ONE, "2026-07-19T15:10:00Z")
    _dump(root / "sources/registry.json", registry())
    if git:
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "news: 2026-07-19T15:10Z +2")

    # -- batch two: the trade event is confirmed, the grid event is added ----------------
    _dump(root / event_path(trade), trade)
    _dump(root / event_path(grid), grid)
    _dump_lines(root / "corrections/2026-07.jsonl", [correction()])
    _dump_lines(
        root / "updates/2026/07/19/1840.jsonl",
        [
            manifest(
                UPD_TWO,
                BLD_TWO,
                "2026-07-19T18:40:00Z",
                added=[EVT_GRID],
                confirmed=[EVT_TRADE],
                corrected=[],
            )
        ],
    )
    _write_feed(
        root,
        [(record, event_path(record)) for record in (grid, trade, quake)],
        BLD_TWO,
        "2026-07-19T18:40:00Z",
    )
    if git:
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "news: 2026-07-19T18:40Z +1 ~1")

    return root


def _write_feed(
    root: Path, pairs: list[tuple[dict[str, Any], str]], build_id: str, generated_at: str
) -> None:
    """Write ``latest.json``, ``latest.jsonl`` and ``latest.md`` for one batch.

    All three from one list, so the feed files cannot disagree -- which is the invariant
    ``gitnews validate`` checks and therefore the one this helper must not fake.
    """
    summaries = [summary_of(record, path) for record, path in pairs]
    statuses = ("signal", "developing", "confirmed", "disputed", "resolved", "retracted", "dismissed")
    topics = ("business", "climate", "health", "politics", "science", "security", "technology", "world")
    document = {
        "build_id": build_id,
        "counts": {
            "by_status": {s: sum(1 for x in summaries if x["status"] == s) for s in statuses},
            "by_topic": {t: sum(1 for x in summaries if t in x["topics"]) for t in topics},
            "events": len(summaries),
        },
        "data_status": "fixture",
        "events": summaries,
        "generated_at": generated_at,
        "schema_version": SCHEMA_VERSION,
        "window": {
            "extended_days": 14,
            "extended_statuses": ["developing", "disputed"],
            "from": "2026-07-05T18:40:00Z",
            "recent_hours": 72,
            "to": generated_at,
        },
    }
    _dump(root / "latest.json", document)
    _dump_lines(root / "latest.jsonl", summaries)
    (root / "latest.md").write_text(
        BANNER + f"# Latest — {generated_at}\n", encoding="utf-8"
    )


@pytest.fixture(scope="module")
def ledger(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A committed ledger, built once per test module.

    Module-scoped because building it runs ``git init`` and two commits, and every test that
    uses it only reads. Imported into each CLI test module by name, which is what makes pytest
    see it as a fixture there.
    """
    return build_ledger(tmp_path_factory.mktemp("ledger"))


@pytest.fixture(scope="module")
def bare_ledger(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same ledger with no Git history, for the commands that must work without one."""
    return build_ledger(tmp_path_factory.mktemp("bare"), git=False)
