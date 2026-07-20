# Example output

> **Status: synthetic.** Every record on this page was produced by the publisher from the
> **fixture corpus**. Every country, organisation, publisher and event is invented; country codes
> are ISO 3166-1 *user-assigned* (`XA`, `XB`, `XC`) and every URL uses an RFC 2606 reserved
> `.example` domain. Nothing here is a statement about the real world.
>
> This page exists because [ADR-0011](../governance/decisions/ADR-0011-no-synthetic-data-at-repo-root.md)
> keeps generated data out of the repository root. Without it there would be no way to see what the
> ledger looks like without running the test suite, so ADR-0011 records this file as its
> compensating control.

Everything below is byte-for-byte what the publisher emits, at the pinned build time
`2026-07-19T19:00:00Z`. Two runs over the same corpus produce identical bytes — that is the
Phase 1 exit criterion.

---

## The published tree

```text
corrections/2026-07.jsonl
digests/daily/2026-07-19.md
events/2026/07/19/14/evt_01K0A2Z6RMTH7N4J9W8G5A2E01.json
events/2026/07/19/15/evt_01K0A2Z6RMTH7N4J9W8G5A2E02.json
events/2026/07/19/16/evt_01K0A2Z6RMTH7N4J9W8G5A2E03.json
events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json
events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E05.json
latest.json
latest.jsonl
latest.md
rankings/business.json
rankings/climate.json
rankings/global.json
rankings/health.json
rankings/politics.json
rankings/science.json
rankings/security.json
rankings/technology.json
rankings/world.json
sources/registry.json
updates/2026/07/19/1900.jsonl
```

---

## `latest.md` — for people

The synthetic-data banner is emitted whenever `data_status` is `fixture`. A live build omits it.

```markdown
<!-- data_status: fixture -- SYNTHETIC DATA, NOT NEWS. Every entity below is invented. -->

> ## SYNTHETIC DATA — THIS IS NOT NEWS
>
> Every event, organisation, publisher, person and place below is **invented**.
> Country codes are ISO 3166-1 *user-assigned* codes (`XA`, `XB`, `XC`) and every
> URL uses an RFC 2606 reserved domain, so nothing here can collide with, or be
> read as a statement about, anything real.
>
> `data_status: fixture` — see [STATUS.md](STATUS.md).

---

# Latest — 19:00 UTC, 19 July 2026

5 event(s) in the active window (72h, extended to 14d for unsettled events). Ordered by rank score.

## 1. Meridia extends export licensing to five-axis machining centres

**Status:** developing · **Importance:** 0.464 · **Confidence:** 0.9

The revised Meridian controlled-equipment schedule adds five-axis machining centres to the categories requiring an export licence, effective 1 August 2026.

Sources: 1 independent · First seen: 18:15 UTC · Updated: 18:45 UTC · Version: 2

[Event record](events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json) · [History](../../commits/main/events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json)

---

## 2. Meridian Ministry of Trade revises export licensing for precision machining equipment

**Status:** confirmed · **Importance:** 0.454 · **Confidence:** 0.934

The Meridian Ministry of Trade published a revised controlled-equipment export schedule covering 51 equipment categories, expanding licensing requirements for precision machining equipment from 1 August 2026. Kestrel Islands transhipment operators expect additional documentation.
```

_(truncated for length)_

---

## `latest.json` — for software

A **summary projection**: 5 events, each carrying the pinned
`EventSummary` fields and a `path` to its full record. Claims and sources live in the event file,
not here. Shown with one event.

```json
{
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2G01",
  "counts": {
    "by_status": {
      "confirmed": 2,
      "developing": 1,
      "dismissed": 1,
      "disputed": 0,
      "resolved": 0,
      "retracted": 1,
      "signal": 0
    },
    "by_topic": {
      "business": 3,
      "climate": 0,
      "health": 0,
      "politics": 4,
      "science": 1,
      "security": 0,
      "technology": 1,
      "world": 1
    },
    "events": 5
  },
  "data_status": "fixture",
  "events": [
    {
      "confidence": 0.9,
      "first_seen": "2026-07-19T18:15:00Z",
      "headline": "Meridia extends export licensing to five-axis machining centres",
      "id": "evt_01K0A2Z6RMTH7N4J9W8G5A2E04",
      "importance": 0.464,
      "independent_source_count": 1,
      "last_change_type": "added",
      "last_updated": "2026-07-19T18:45:00Z",
      "locations": [
        "XB"
      ],
      "path": "events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json",
      "status": "developing",
      "summary": "The revised Meridian controlled-equipment schedule adds five-axis machining centres to the categories requiring an export licence, effective 1 August 2026.",
      "topics": [
        "business",
        "politics"
      ],
      "version": 2
    }
  ],
  "generated_at": "2026-07-19T19:00:00Z",
  "schema_version": "0.1.0",
  "window": {
    "extended_days": 14,
    "extended_statuses": [
      "developing",
      "disputed"
    ],
    "from": "2026-07-05T19:00:00Z",
    "recent_hours": 72,
    "to": "2026-07-19T19:00:00Z"
  }
}
```

---

## An event record

The canonical object. Note `independent_source_count: 2` against three sources — two share the
`meridian-wire-service` independence group, so they corroborate once, not twice.

```json
{
  "$schema": "../../../../../schema/event.schema.json",
  "claims": [
    {
      "claim_type": "policy_change",
      "confidence": 0.96,
      "core": true,
      "evidence": [
        {
          "quote": "The Meridian Ministry of Trade published a revised controlled-equipment export schedule on Sunday.",
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D05",
          "span_hash": "sha256-16:fcb7430eb6070822",
          "stance": "supports"
        },
        {
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D06",
          "span_hash": "sha256-16:89b8586df94b457c",
          "stance": "supports"
        },
        {
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D07",
          "span_hash": "sha256-16:e06215b9eff2c4e3",
          "stance": "supports"
        },
        {
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D10",
          "span_hash": "sha256-16:ec3000ff8470ea80",
          "stance": "supports"
        }
      ],
      "extractor_version": "claims-0.1.0",
      "first_seen": "2026-07-19T15:10:00Z",
      "human_reviewed": false,
      "id": "clm_01K0A2Z6RMTH7N4J9W8G5A2C04",
      "last_evaluated": "2026-07-19T17:40:00Z",
      "ruleset_version": "v1",
      "status": "verified",
      "text": "The Meridian Ministry of Trade revised its controlled-equipment export schedule."
    },
    {
      "claim_type": "quantity",
      "confidence": 0.92,
      "core": true,
      "evidence": [
        {
          "quote": "The revised controlled-equipment schedule covers 51 equipment categories.",
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D07",
          "span_hash": "sha256-16:e83ef735853adc93",
          "stance": "supports"
        },
        {
          "quote": "Operators are reviewing all 51 controlled categories in the revised schedule.",
          "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2D10",
          "span_hash": "sha256-16:c2fe32daabc11f4a",
          "stance": "supports"
```

_(truncated for length)_

---

## The update manifest

One per publication batch, at `updates/YYYY/MM/DD/HHMM.jsonl`. This is what a consumer reads to
learn what changed without diffing the tree. All eleven change classes are always present, so a
consumer never has to distinguish "absent" from "empty".

```json
{
  "added": [
    "evt_01K0A2Z6RMTH7N4J9W8G5A2E01",
    "evt_01K0A2Z6RMTH7N4J9W8G5A2E02",
    "evt_01K0A2Z6RMTH7N4J9W8G5A2E03",
    "evt_01K0A2Z6RMTH7N4J9W8G5A2E04",
    "evt_01K0A2Z6RMTH7N4J9W8G5A2E05"
  ],
  "base_commit": null,
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2G01",
  "commit": null,
  "confirmed": [],
  "corrected": [],
  "counts": {
    "added": 5,
    "confirmed": 0,
    "corrected": 0,
    "merged": 0,
    "metadata_only": 0,
    "modified": 0,
    "rank_changed": 0,
    "removed": 0,
    "retracted": 0,
    "split": 0,
    "superseded": 0
  },
  "data_status": "fixture",
  "id": "upd_01K0A2Z6RMTH7N4J9W8G5A2G01",
  "merged": [],
  "metadata_only": [],
  "modified": [],
  "published_at": "2026-07-19T19:00:00Z",
  "rank_changed": [],
  "removed": [],
  "retracted": [],
  "schema_version": "0.1.0",
  "split": [],
  "superseded": []
}
```

---

## The commit

```text
news: 2026-07-19T19:00Z +5

build: bld_01K0A2Z6RMTH7N4J9W8G5A2G01
schema: 0.1.0
events-added: 5
```

`+` added · `~` modified, confirmed, superseded, merged, split, rank-changed · `!` corrected or
retracted · `-` left the active window. A symbol is omitted when its count is zero, and
`metadata_only` contributes to no symbol — a commit subject never implies material change where
there is none.

---

## Rankings

`rankings/global.json` plus one file per topic. Every entry carries the score breakdown that
`gitnews explain-rank` prints, including negative contributions.

```json
{
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2G01",
  "data_status": "fixture",
  "entries": [
    {
      "components": {
        "affected_population": 0.031,
        "confidence_penalty": -0.01,
        "duplication_penalty": 0.0,
        "economic_consequence": 0.084,
        "escalation_potential": 0.021,
        "geographic_scope": 0.034,
        "institutional_consequence": 0.072,
        "irreversibility": 0.032,
        "novelty": 0.03,
        "persistence": 0.042,
        "policy_significance": 0.076,
        "scientific_significance": 0.007,
        "security_consequence": 0.044
      },
      "confidence": 0.9,
      "event_id": "evt_01K0A2Z6RMTH7N4J9W8G5A2E04",
      "freshness": 0.995,
      "headline": "Meridia extends export licensing to five-axis machining centres",
      "importance": 0.464,
      "path": "events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json",
      "rank": 1,
      "rank_score": 0.463
    }
  ],
  "generated_at": "2026-07-19T19:00:00Z",
  "profile": "global",
  "schema_version": "0.1.0",
  "weights": {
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
    "security_consequence": 0.1
  }
}
```

`freshness` and `rank_score` appear **here and only here**. They are time-dependent, so storing them
on the event would rewrite every event file on every batch and destroy the diff — see
[ADR-0006](../governance/decisions/ADR-0006-freshness-removed-from-event.md).

