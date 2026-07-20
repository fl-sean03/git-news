<div align="center">

# GIT News

### A continuously updated diff of the world.

**Version-controlled news infrastructure for humans, software, and autonomous agents.**

[![Validate](https://img.shields.io/github/actions/workflow/status/fl-sean03/git-news/validate.yml?branch=main&label=validate&style=flat-square)](../../actions)
[![Latest update](https://img.shields.io/github/last-commit/fl-sean03/git-news?label=last%20update&style=flat-square)](../../commits/main)
[![Schema](https://img.shields.io/badge/schema-0.1.0-111111?style=flat-square)](schema/event.schema.json)
[![License](https://img.shields.io/badge/code-Apache--2.0-111111?style=flat-square)](LICENSE-CODE)
[![Data license](https://img.shields.io/badge/data-CC%20BY--NC%204.0-111111?style=flat-square)](LICENSE-DATA)
[![Status](https://img.shields.io/badge/status-early%20development-d29922?style=flat-square)](STATUS.md)

[**Read the latest**](latest.md) · [**Browse events**](events/) · [**View the raw feed**](latest.json) · [**API docs**](docs/API.md) · [**Subscribe**](docs/SUBSCRIBE.md)

</div>

---

> ### ⚠️ Status: early development
>
> **No feed is published. Nothing in this repository describes the real world.**
>
> The README below describes GIT News as it is intended to work when complete. It is written in the present tense deliberately — it is the contract the implementation is being built against. Parts of it now exist; most of it does not.
>
> **What exists and is tested:** the frozen public schemas (`0.1.0`), the deterministic publisher, the ranking and editorial-policy engines, the `gitnews` CLI in local-repository mode, and a synthetic fixture corpus that exercises the full publication loop. Two rebuilds of the same corpus are byte-identical.
>
> **Not yet available:** any live feed. There is **no ingestion** — not one real source has ever been read — and therefore no `latest.md` / `latest.json` / `latest.jsonl`, no event, update, ranking, digest, or archive files in this repository. Also absent: deduplication and clustering at scale, the HTTP API, the webhook relay, the SSE stream, RSS/Atom feeds, and the npm / PyPI / Go / Cargo SDKs and Homebrew tap. Install and clone commands in this document **will not work**, and the hosted endpoints (`relay.git-news.local`, `stream.git-news.local`) are placeholders.
>
> **Every example below is synthetic.** All events, publishers, organisations and places are invented, using ISO 3166-1 user-assigned country codes and RFC 2606 reserved domains, and every record carries `data_status: fixture`.
>
> [`STATUS.md`](STATUS.md) is authoritative and component-by-component. Where it and this file disagree, it is correct.

---

```diff
+ Major earthquake reported near City X
+ National agency confirms magnitude 7.1
~ Casualty estimate updated from 20 to 43
~ Event status upgraded from developing to confirmed
- Earlier tsunami warning withdrawn
```

GIT News is a public, continuously updated news ledger stored in Git.

Every event, source, correction, ranking change, and retraction is recorded as structured data and preserved in version history. Humans can read it. Applications can parse it. Agents can pull only the latest diff and understand what materially changed in the world.

```bash
git pull
```

That is the interface.

---

## What GIT News is

Traditional news systems distribute articles. GIT News distributes **state changes**.

An article is treated as evidence. The primary object is the real-world event it describes.

Ten outlets covering the same development do not become ten duplicate stories. They become one evolving event with ten sources, a visible confidence history, and an auditable record of every substantive change.

GIT News provides:

- continuously updated global and topic-specific feeds;
- canonical event IDs that persist across updates;
- structured claims with source-level provenance;
- cross-source deduplication and event clustering;
- confidence, importance, verification, and freshness scores;
- explicit corrections, supersessions, and retractions;
- Markdown for humans;
- JSON, JSONL, RSS, Atom, and WebSub for software;
- Git commits for auditability and incremental synchronization;
- webhook, SSE, and GitHub Actions delivery;
- immutable historical archives.

No paywall. No proprietary client. No opaque ranking state.

Clone it, fork it, mirror it, audit it, or build on top of it.

---

## See what changed

### Human-readable feed

```bash
cat latest.md
```

```markdown
# Latest — 19:00 UTC, 19 July 2026

5 event(s) in the active window (72h, extended to 14d for unsettled events).
Ordered by rank score.

## 1. Meridia extends export licensing to five-axis machining centres

**Status:** developing · **Importance:** 0.464 · **Confidence:** 0.9

The revised Meridian controlled-equipment schedule adds five-axis machining
centres to the categories requiring an export licence, effective 1 August 2026.

Sources: 1 independent · First seen: 18:15 UTC · Updated: 18:45 UTC · Version: 2
```

> Every example in this document uses the **synthetic fixture corpus**: invented countries
> (ISO 3166-1 *user-assigned* codes `XA`, `XB`, `XC`), invented organisations, and RFC 2606
> reserved `.example` domains. Nothing here can be read as a statement about anything real.
> Generated Markdown carries a `SYNTHETIC DATA` banner and every record carries
> `data_status: fixture`.

### Machine-readable feed

```bash
jq '.events[0]' latest.json
```

```json
{
  "id": "evt_01K0A2Z6RMTH7N4J9W8G5A2E04",
  "headline": "Meridia extends export licensing to five-axis machining centres",
  "status": "developing",
  "first_seen": "2026-07-19T18:15:00Z",
  "last_updated": "2026-07-19T18:45:00Z",
  "importance": 0.464,
  "confidence": 0.9,
  "topics": ["business", "politics"],
  "locations": ["XB"],
  "independent_source_count": 1,
  "last_change_type": "added",
  "version": 2,
  "path": "events/2026/07/19/18/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json"
}
```

`latest.json` carries a **summary projection** of each event, not the full record. Claims and
sources live in the event file at `path`. The projection is pinned in
[`docs/DATA_MODEL.md`](docs/DATA_MODEL.md) and enforced by
[`schema/latest.schema.json`](schema/latest.schema.json).

### Git-native diff

```bash
git pull --quiet
git diff HEAD@{1}..HEAD -- updates/
```

### Latest material changes only

```bash
gitnews diff --since 2h --importance 0.70
```

---

## Start here

### Clone the live repository

```bash
git clone --filter=blob:none --depth=1 \
  https://github.com/fl-sean03/git-news.git

cd git-news
```

The live repository contains the rolling active window, current rankings, recent updates, and pointers to historical archives.

### Install the CLI

```bash
npm install -g @git-news/cli
```

or:

```bash
brew install git-news/tap/gitnews
```

Then:

```bash
gitnews latest
gitnews watch
gitnews search "export licensing"
gitnews diff --since 30m
gitnews event evt_01K0A2Z6RMTH7N4J9W8G5A2E04
```

### Pull without cloning

```bash
curl -L \
  https://raw.githubusercontent.com/fl-sean03/git-news/main/latest.json
```

### Subscribe to updates

```bash
gitnews subscribe \
  --topic technology \
  --importance 0.80 \
  --webhook https://example.com/hooks/news
```

See [subscription options](docs/SUBSCRIBE.md).

---

## Choose your interface

| Interface | Best for | Entry point |
|---|---|---|
| `latest.md` | People, terminals, quick reading | [`latest.md`](latest.md) |
| `latest.json` | Applications and lightweight clients | [`latest.json`](latest.json) |
| `latest.jsonl` | Streaming and append-oriented workflows | [`latest.jsonl`](latest.jsonl) |
| Git commits | Auditing, incremental sync, reproducibility | [`commits`](../../commits/main) |
| Event files | Canonical event records | [`events/`](events/) |
| Hourly digests | Scheduled summaries | [`digests/hourly/`](digests/hourly/) |
| Daily digests | Human and archival review | [`digests/daily/`](digests/daily/) |
| Rankings | Topic and global importance views | [`rankings/`](rankings/) |
| RSS / Atom | Feed readers | [`feeds/`](feeds/) |
| Webhooks | Reactive systems | [`docs/WEBHOOKS.md`](docs/WEBHOOKS.md) |
| Server-Sent Events | Continuous clients | [`docs/STREAMING.md`](docs/STREAMING.md) |
| GraphQL API | Flexible application queries | [`docs/API.md`](docs/API.md) |

---

## Repository layout

```text
git-news/
├── README.md
├── STATUS.md
├── latest.md
├── latest.json
├── latest.jsonl
│
├── events/
│   └── 2026/
│       └── 07/
│           └── 19/
│               └── 18/
│                   └── evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json
│
├── updates/
│   └── 2026/
│       └── 07/
│           └── 19/
│               ├── 1830.jsonl
│               ├── 1835.jsonl
│               └── 1840.jsonl
│
├── rankings/
│   ├── global.json
│   ├── technology.json
│   ├── politics.json
│   ├── business.json
│   ├── science.json
│   └── world.json
│
├── digests/
│   ├── hourly/
│   └── daily/
│
├── feeds/
│   ├── global.xml
│   ├── technology.xml
│   └── politics.xml
│
├── sources/
│   ├── registry.json
│   ├── reliability.json
│   └── ownership.json
│
├── corrections/
│   └── 2026-07.jsonl
│
├── schema/
│   ├── event.schema.json
│   ├── claim.schema.json
│   ├── source.schema.json
│   ├── update.schema.json
│   └── webhook.schema.json
│
├── archives/
│   └── index.json
│
└── docs/
    ├── API.md
    ├── DATA_MODEL.md
    ├── METHODOLOGY.md
    ├── RANKING.md
    ├── SOURCES.md
    ├── SUBSCRIBE.md
    ├── WEBHOOKS.md
    └── SELF_HOSTING.md
```

---

## The event model

Each event is a durable record of a real-world development.

```json
{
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
    }
  ],
  "confidence": 0.934,
  "data_status": "fixture",
  "entities": [
    {
      "id": "geo-xb",
      "name": "Meridia",
      "type": "country"
    },
    {
      "id": "org-meridian-ministry-of-trade",
      "name": "Meridian Ministry of Trade",
      "type": "organization"
    }
  ],
  "first_seen": "2026-07-19T15:10:00Z",
  "headline": "Meridian Ministry of Trade revises export licensing for precision machining equipment",
  "id": "evt_01K0A2Z6RMTH7N4J9W8G5A2E02",
  "importance": 0.454,
  "independent_source_count": 2,
  "language": "en",
  "last_change_type": "added",
  "last_updated": "2026-07-19T18:15:00Z",
  "locations": [
    "XB"
  ],
  "provenance": {
    "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2G01",
    "code_version": "0.1.0",
    "ruleset_version": "v1",
    "schema_version": "0.1.0"
  },
  "published_at": "2026-07-19T19:00:00Z",
  "schema_version": "0.1.0",
  "slug": "meridia-export-licensing-revision",
  "sources": [
    {
      "content_hash": "sha256:5f86e19e2d1107eb945d0a07cb65901d7f585c8dc6b5a6845c37334728584f42",
      "id": "src_01K0A2Z6RMTH7N4J9W8G5A2D05",
      "independence_group": "meridian-wire-service",
      "language": "en",
      "published_at": "2026-07-19T15:02:00Z",
      "publisher_id": "pub_01K0A2Z6RMTH7N4J9W8G5A2M6V",
      "publisher_name": "Meridian Wire Service",
      "reliability_tier": "A",
      "retrieved_at": "2026-07-19T15:09:40Z",
      "source_type": "primary_reporting",
      "title": "Meridia revises export licensing for precision machining equipment",
      "url": "https://mws.example/wire/2026/07/19/meridia-export-licensing"
    },
    {
      "content_hash": "sha256:21fdd19424d6826a44adaaaa7057fbb564bd1a1be0e857472b72f353fa334c38",
      "id": "src_01K0A2Z6RMTH7N4J9W8G5A2D06",
      "independence_group": "meridian-wire-service",
      "language": "en",
      "published_at": "2026-07-19T16:20:00Z",
      "publisher_id": "pub_01K0A2Z6RMTH7N4J9W8G5A2P04",
      "publisher_name": "Continental News Syndicate",
      "reliability_tier": "B",
      "retrieved_at": "2026-07-19T16:31:07Z",
      "source_type": "secondary_reporting",
      "title": "Meridia revises export licensing for precision machining equipment",
      "url": "https://cns.example/world/2026/07/19/meridia-export-licensing"
    },
    {
      "content_hash": "sha256:9cc986f35acbb0141fb8ac3c977212736486347bb84987e3816da3825e4edd57",
      "id": "src_01K0A2Z6RMTH7N4J9W8G5A2D10",
      "independence_group": "kestrel-chronicle",
      "language": "en",
      "published_at": "2026-07-19T17:24:00Z",
      "publisher_id": "pub_01K0A2Z6RMTH7N4J9W8G5A2P03",
      "publisher_name": "The Kestrel Chronicle",
      "reliability_tier": "B",
      "retrieved_at": "2026-07-19T17:35:29Z",
      "source_type": "primary_reporting",
      "title": "Kestrel transhipment operators weigh Meridian licensing changes",
      "url": "https://kc.example/2026/07/19/kestrel-transhipment-meridian-licensing"
    }
  ],
  "status": "confirmed",
  "summary": "The Meridian Ministry of Trade published a revised controlled-equipment export schedule covering 51 equipment categories, expanding licensing requirements for precision machining equipment from 1 August 2026. Kestrel Islands transhipment operators expect additional documentation.",
  "superseded_by": null,
  "supersedes": null,
  "topics": [
    "business",
    "politics"
  ],
  "version": 4
}
```

This is a real record produced by the pipeline from the synthetic fixture corpus — it is
byte-for-byte a file the publisher emits, and it validates against
[`event.schema.json`](schema/event.schema.json). Note `independent_source_count: 2` against three
sources: two of them share the `meridian-wire-service` independence group, so they corroborate
once, not twice. That is the whole of the source-independence argument, visible in one field.

The canonical schema lives in [`schema/event.schema.json`](schema/event.schema.json).

---

## Update semantics

Every published change is classified.

| Type | Meaning |
|---|---|
| `added` | A newly identified event entered the public feed |
| `modified` | Material information changed |
| `confirmed` | Previously developing information met confirmation thresholds |
| `corrected` | A factual field or claim was corrected |
| `superseded` | A newer event replaced an older event object |
| `merged` | Duplicate event clusters were consolidated |
| `split` | One event was separated into multiple distinct events |
| `retracted` | The event or claim was withdrawn |
| `rank_changed` | Importance ranking moved materially |
| `metadata_only` | Non-substantive metadata changed |

A normal update commit looks like:

```text
news: 2026-07-19T18:40Z +14 ~9 !2 -1
```

Where:

```text
+ added
~ modified
! corrected or retracted
- removed from active feed
```

The full update manifest is stored beside the commit in `updates/YYYY/MM/DD/HHMM.jsonl`.

---

## Trust and provenance

GIT News is designed to show not only **what it believes**, but **why**.

Every substantive claim includes:

- the sources that support it;
- the publication time of each source;
- source type and independence group;
- whether the source is primary, official, eyewitness, expert, or secondary;
- confidence at the claim and event levels;
- the history of changes to that confidence;
- explicit contradiction and dispute records;
- correction and retraction state.

### Event status

| Status | Meaning |
|---|---|
| `signal` | A potentially newsworthy development has been detected |
| `developing` | Multiple signals exist, but material facts remain unsettled |
| `confirmed` | Core facts meet the published verification threshold |
| `disputed` | Reliable sources materially disagree |
| `resolved` | The active development has reached a stable conclusion |
| `retracted` | The event record is no longer supported |

### Source independence

Ten syndicated copies of one wire report count as one source group, not ten independent confirmations.

Source independence is derived from:

- ownership;
- syndication;
- shared reporting chains;
- direct citation;
- common press releases;
- copied or near-duplicate language;
- known institutional relationships.

The source registry and independence graph are public in [`sources/`](sources/).

### Corrections are permanent

Corrections never silently overwrite history.

The current event file reflects the latest known state. The Git history preserves every previous state. A normalized correction record is also appended to [`corrections/`](corrections/).

Read the full methodology in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md).

---

## Architecture

```mermaid
flowchart LR
    A[Public sources] --> B[Ingestion]
    B --> C[Normalization]
    C --> D[Deduplication]
    D --> E[Event clustering]
    E --> F[Claim extraction]
    F --> G[Verification and scoring]
    G --> H[Editorial rules engine]
    H --> I[Canonical event store]
    I --> J[Git publisher]

    J --> K[Markdown]
    J --> L[JSON / JSONL]
    J --> M[RSS / Atom]
    J --> N[Webhooks]
    J --> O[SSE]
    J --> P[Archives]
```

The publication pipeline is deterministic from the normalized event store. Given the same source inputs, model versions, rules, and configuration, the resulting repository state can be reproduced.

### Core services

| Service | Responsibility |
|---|---|
| Ingest | Collects permitted source material and metadata |
| Normalize | Converts source records into a common document model |
| Cluster | Groups reports describing the same real-world event |
| Verify | Evaluates claims, contradictions, and source independence |
| Rank | Scores importance, confidence, recency, and impact |
| Publish | Generates repository artifacts and commits changes |
| Relay | Delivers webhooks, SSE updates, and filtered subscriptions |
| Archive | Produces immutable snapshots and long-term indexes |

---

## Ranking

The global feed is not a popularity contest.

Importance scoring combines:

- geographic scope;
- affected population;
- economic significance;
- policy and institutional consequence;
- scientific or technical significance;
- irreversibility;
- escalation potential;
- source diversity;
- novelty;
- persistence over time.

Engagement metrics are not used as a direct proxy for importance.

Topic rankings use separate weighting profiles. A development can rank highly in `science` without appearing near the top of the global feed.

Every ranked event includes a score breakdown:

```bash
gitnews explain-rank evt_01K0A2Z6RMTH7N4J9W8G5A2E04
```

```text
importance: 0.93
├── institutional consequence  0.97
├── economic significance      0.91
├── geographic scope           0.86
├── novelty                    0.82
├── persistence                0.95
└── uncertainty penalty       -0.04
```

See [`docs/RANKING.md`](docs/RANKING.md).

---

## Webhooks

Subscribe to the complete feed or a filtered subset.

```bash
curl -X POST https://relay.git-news.local/v1/subscriptions \
  -H "Authorization: Bearer $GIT_NEWS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://example.com/hooks/news",
    "topics": ["technology", "science"],
    "minimum_importance": 0.80,
    "change_types": ["added", "confirmed", "corrected", "retracted"]
  }'
```

Payload:

```json
{
  "id": "upd_01K0A2Z6RMTH7N4J9W8G5A2U08",
  "published_at": "2026-07-19T18:40:03Z",
  "commit": "8d6a3b2c80f72c6b",
  "events": {
    "added": 14,
    "modified": 9,
    "corrected": 1,
    "retracted": 1
  },
  "topics": ["technology", "politics", "world"],
  "manifest_url": "/updates/2026/07/19/1840.jsonl"
}
```

Webhook payloads are signed with HMAC-SHA256. Delivery is retried with exponential backoff. Consumers can replay missed updates by commit or update ID.

See [`docs/WEBHOOKS.md`](docs/WEBHOOKS.md).

---

## Streaming

Connect to the public Server-Sent Events stream:

```bash
curl -N \
  -H "Accept: text/event-stream" \
  "https://stream.git-news.local/v1/events?topic=technology&importance_gte=0.8"
```

Example:

```text
event: event.modified
id: upd_01K0A2Z6RMTH7N4J9W8G5A2U08

data: {"event_id":"evt_01K0A2Z6RMTH7N4J9W8G5A2E04","version":7}
```

For high-volume applications, use the JSONL update feed or mirror the repository.

---

## Query examples

### Top confirmed technology events

```bash
jq '
  [.events[]
    | select(.status == "confirmed")
    | select(.topics | index("technology"))]
  | sort_by(.importance)
  | reverse
  | .[0:10]
' latest.json
```

### Corrections in the last 24 hours

```bash
gitnews corrections --since 24h
```

### Events involving a specific organization

```bash
gitnews search \
  --entity "Aurelian Dynamics" \
  --since 7d \
  --format json
```

### Track an event across versions

```bash
git log -p -- \
  events/2026/07/19/evt_01K0A2Z6RMTH7N4J9W8G5A2E04.json
```

### Compare two historical states

```bash
gitnews diff \
  --from 2026-07-19T12:00:00Z \
  --to   2026-07-19T18:00:00Z \
  --topic politics
```

---

## SDKs

Official clients:

```bash
npm install @git-news/sdk
pip install git-news
go get github.com/git-news/go
cargo add git-news
```

JavaScript:

```javascript
import { GitNews } from "@git-news/sdk";

const news = new GitNews();

const events = await news.latest({
  topics: ["technology"],
  minimumImportance: 0.8,
  status: ["confirmed", "developing"]
});

for (const event of events) {
  console.log(event.headline);
}
```

Python:

```python
from git_news import GitNews

client = GitNews()

for event in client.latest(
    topics=["science"],
    minimum_importance=0.75,
):
    print(event.headline)
```

---

## GitHub Actions

Trigger a workflow when the news repository updates:

```yaml
name: React to GIT News

on:
  repository_dispatch:
    types: [git-news-update]

jobs:
  process:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Pull latest news
        run: |
          git clone --depth=2 https://github.com/fl-sean03/git-news.git news
          cd news
          git diff HEAD~1..HEAD -- updates/
```

A reusable action is also available:

```yaml
- uses: git-news/watch@v1
  with:
    topics: technology,science
    minimum-importance: "0.80"
```

---

## Mirror the feed

GIT News is intentionally easy to replicate.

```bash
git clone --mirror https://github.com/fl-sean03/git-news.git
cd git-news.git
git remote add backup ssh://git@example.com/data/git-news.git
git push --mirror backup
```

For long-term storage, mirror both the live repository and the archive index in [`archives/index.json`](archives/index.json).

Quarterly archives are immutable and content-addressed.

---

## Self-hosting

The full stack can be deployed with Docker Compose:

```bash
git clone https://github.com/fl-sean03/git-news-platform.git
cd git-news-platform

cp .env.example .env
docker compose up -d
```

Minimum services:

```text
PostgreSQL
Redis
Object storage
Ingestion workers
Event pipeline
Publisher
Webhook relay
API
```

A local-only deployment can publish to a private Git repository and operate without the public relay.

See [`docs/SELF_HOSTING.md`](docs/SELF_HOSTING.md).

---

## Data retention and archives

The live repository is optimized for frequent pulls.

It contains:

- the current canonical event state;
- the rolling active update window;
- recent digests;
- current rankings;
- source registry snapshots;
- archive pointers.

Historical data is segmented into immutable quarterly repositories and compressed release artifacts.

```text
git-news-archive-2026-q1
git-news-archive-2026-q2
git-news-archive-2026-q3
git-news-archive-2026-q4
```

This keeps the live repository fast while preserving the complete public record.

---

## Content policy

GIT News stores factual event descriptions, structured metadata, source attribution, and original summaries.

It does not republish full copyrighted articles.

Source records may include:

- publisher;
- author;
- title;
- canonical URL;
- publication time;
- source classification;
- limited quotation where legally permitted;
- claim-support relationships;
- content fingerprinting used for deduplication.

Source access must comply with applicable licenses, contracts, platform terms, robots directives, and law.

See [`docs/SOURCES.md`](docs/SOURCES.md).

---

## Reliability

The public status page tracks:

- last successful publication;
- ingestion lag;
- source coverage;
- event pipeline latency;
- webhook delivery;
- archive integrity;
- schema compatibility.

Current status is available in [`STATUS.md`](STATUS.md).

Published files are validated against their JSON Schemas before commit. Invalid artifacts cannot enter the main branch.

Release snapshots include SHA-256 checksums and signed provenance attestations.

---

## Security

Report vulnerabilities privately through the repository security advisory interface.

Do not open public issues for:

- credential exposure;
- signature bypasses;
- webhook verification flaws;
- source manipulation vulnerabilities;
- pipeline injection;
- unauthorized feed publication;
- archive integrity failures.

See [`SECURITY.md`](SECURITY.md).

---

## Contributing

GIT News accepts contributions to:

- source adapters;
- schemas;
- ranking methodology;
- entity resolution;
- event deduplication;
- language support;
- client libraries;
- documentation;
- reliability tooling;
- correction review.

Start with [`CONTRIBUTING.md`](CONTRIBUTING.md).

### Propose a source

```bash
gitnews source propose \
  --name "Example Public Agency" \
  --url "https://example.gov/updates" \
  --type official_primary
```

### Submit a correction

```bash
gitnews correction propose \
  --event evt_01K0A2Z6RMTH7N4J9W8G5A2E04 \
  --claim clm_01K0A2Z6RMTH7N4J9W8G5A2C04 \
  --reason "The effective date is August 1, not July 31." \
  --source https://example.gov/final-rule
```

Corrections require evidence. Disagreement with framing is not, by itself, a factual correction.

---

## Governance

GIT News is maintained as public information infrastructure.

Changes to the following require a public proposal and review period:

- event schema;
- verification thresholds;
- ranking methodology;
- correction policy;
- source inclusion rules;
- archive format;
- governance model.

Editorial and technical decisions are recorded in [`governance/decisions/`](governance/decisions/).

No sponsor, donor, government, company, or publisher can purchase ranking priority, suppress an event, or alter a correction record.

Funding disclosures are published in [`FUNDING.md`](FUNDING.md).

---

## Principles

1. **Events over articles**  
   The world is the object. Coverage is evidence.

2. **History over overwrite**  
   Every meaningful change remains inspectable.

3. **Provenance over authority**  
   Trust should be traceable, not asserted.

4. **Structured by default**  
   Humans and machines receive the same underlying record.

5. **Corrections are first-class data**  
   Error handling is part of the product, not an afterthought.

6. **Open distribution**  
   No proprietary client is required to access the feed.

7. **Importance over engagement**  
   Popularity is not the same as consequence.

8. **Forkability is resilience**  
   Anyone can mirror the public record.

---

## Frequently asked questions

### Is this an RSS reader?

No. RSS distributes documents from individual publishers. GIT News normalizes many source documents into canonical, continuously updated event records.

### Is this an AI-generated newspaper?

No. Models may assist with extraction, clustering, translation, and summarization, but the product is the structured event ledger, its evidence, and its change history. Model outputs are bounded by published rules and validation.

### Why use Git?

Git provides an existing global protocol for synchronization, integrity, mirroring, version history, branching, review, and reproducibility. It makes every update independently inspectable without requiring a proprietary API.

### Can I use the data commercially?

Not without separate permission. The published data is licensed under [CC BY-NC 4.0](LICENSE-DATA): non-commercial use is free, requires attribution, and requires preserving source links. Individual records may carry additional source restrictions.

The **code and schemas** are separate. They are licensed under [Apache 2.0](LICENSE-CODE) and may be used commercially, including to build clients, parsers, and SDKs against the public feed. See [`LICENSE`](LICENSE) for the full split.

### Can I run my own ranking?

Yes. The canonical event data is independent from the default rankings. Fork the repository or consume the raw event files and apply your own scoring model.

### Can governments or companies request removals?

They can submit corrections, legal notices, or evidence. They cannot silently alter history. Any accepted correction or restriction is recorded according to the published policy.

### How fast is the feed?

Routine publication occurs in five-minute batches. Exceptional high-impact developments may publish immediately. The repository status file records actual observed latency.

### Does GIT News decide what is true?

It records claims, evidence, contradictions, confidence, and status under a public methodology. It does not pretend uncertainty has disappeared when it has not.

---

## License

Code and schemas are licensed under the [Apache License 2.0](LICENSE-CODE). Build on them freely, including commercially — the schemas are the interface, and restricting an interface would prevent anyone from writing a client for a public feed.

Original GIT News data and summaries are licensed under [CC BY-NC 4.0](LICENSE-DATA), except where individual records identify additional source restrictions. Non-commercial use is free and requires attribution; commercial use of the published data requires separate permission.

Trademarks and third-party source material remain the property of their respective owners. Neither license extends to publisher content referenced in the ledger.

See [`LICENSE`](LICENSE) for exactly which paths fall under which terms.

---

<div align="center">

## The world changes continuously.  
## The record should too.

```bash
git clone https://github.com/fl-sean03/git-news.git
```

[Read the latest](latest.md) · [Inspect the methodology](docs/METHODOLOGY.md) · [Build with the data](docs/API.md)

</div>
