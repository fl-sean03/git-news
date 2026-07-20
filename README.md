<div align="center">

# GIT News

### A continuously updated diff of the world.

**Version-controlled news infrastructure for humans, software, and autonomous agents.**

[![Build](https://img.shields.io/github/actions/workflow/status/fl-sean03/git-news/publish.yml?branch=main&label=live%20feed&style=flat-square)](../../actions)
[![Latest update](https://img.shields.io/github/last-commit/fl-sean03/git-news?label=last%20update&style=flat-square)](../../commits/main)
[![Schema](https://img.shields.io/badge/schema-v1.0-111111?style=flat-square)](schema/event.schema.json)
[![License](https://img.shields.io/badge/license-CC%20BY%204.0-111111?style=flat-square)](LICENSE)
[![Status](https://img.shields.io/badge/status-early%20development-d29922?style=flat-square)](STATUS.md)

[**Read the latest**](latest.md) · [**Browse events**](events/) · [**View the raw feed**](latest.json) · [**API docs**](docs/API.md) · [**Subscribe**](docs/SUBSCRIBE.md)

</div>

---

> ### ⚠️ Status: early development
>
> **This repository is a specification and design target, not a running service.**
>
> The README below describes GIT News as it is intended to work when complete. It is written in the present tense deliberately — it is the contract the implementation is being built against. Today, almost none of it exists yet.
>
> **Not yet available:** the live feed, `latest.md` / `latest.json` / `latest.jsonl`, event and update files, rankings, digests, RSS/Atom feeds, archives, the `gitnews` CLI, the npm / PyPI / Go / Cargo SDKs, the Homebrew tap, the webhook relay, and the SSE stream. Install and clone commands in this document **will not work yet**, and the hosted endpoints (`relay.git-news.local`, `stream.git-news.local`) are placeholders.
>
> **What exists:** this README, the repository, and work in progress toward the schema and ingestion pipeline.
>
> Treat every capability below as planned until [`STATUS.md`](STATUS.md) says otherwise. Follow the commit history for real progress.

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
## 18:40 UTC — 19 July 2026

### 1. Major semiconductor export rules revised
**Status:** Confirmed · **Importance:** 0.93 · **Confidence:** 0.98

The United States revised export controls affecting advanced semiconductor
manufacturing equipment. The new rule changes licensing requirements for...

Sources: 12 independent · First seen: 17:58 UTC · Updated: 18:37 UTC
```

### Machine-readable feed

```bash
jq '.events[0]' latest.json
```

```json
{
  "id": "evt_20260719_us_semiconductor_export_rules",
  "headline": "United States revises advanced semiconductor export controls",
  "status": "confirmed",
  "first_seen": "2026-07-19T17:58:12Z",
  "last_updated": "2026-07-19T18:37:44Z",
  "importance": 0.93,
  "confidence": 0.98,
  "topics": ["technology", "politics", "trade"],
  "locations": ["United States"],
  "independent_source_count": 12,
  "change_type": "modified"
}
```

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
gitnews search "semiconductors"
gitnews diff --since 30m
gitnews event evt_20260719_us_semiconductor_export_rules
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
│               └── evt_20260719_us_semiconductor_export_rules.json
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
  "$schema": "../../../schema/event.schema.json",
  "id": "evt_20260719_us_semiconductor_export_rules",
  "version": 7,
  "headline": "United States revises advanced semiconductor export controls",
  "summary": "The United States revised export controls affecting...",
  "status": "confirmed",
  "visibility": "public",

  "first_seen": "2026-07-19T17:58:12Z",
  "last_updated": "2026-07-19T18:37:44Z",
  "published_at": "2026-07-19T18:40:03Z",

  "importance": 0.93,
  "confidence": 0.98,
  "freshness": 0.97,

  "topics": ["technology", "politics", "trade"],
  "entities": [
    {
      "id": "geo_us",
      "name": "United States",
      "type": "country"
    }
  ],
  "locations": ["US"],

  "claims": [
    {
      "id": "clm_01J3A2YHQ0A1",
      "text": "Licensing requirements were expanded for specified equipment.",
      "status": "verified",
      "confidence": 0.99,
      "source_ids": ["src_01", "src_02", "src_03"]
    }
  ],

  "sources": [
    {
      "id": "src_01",
      "publisher": "Example News Service",
      "url": "https://example.com/report",
      "published_at": "2026-07-19T17:55:00Z",
      "source_type": "primary_reporting",
      "independence_group": "example-news-service",
      "supports": ["clm_01J3A2YHQ0A1"]
    }
  ],

  "independent_source_count": 12,
  "language": "en",
  "change_type": "modified",
  "supersedes": null,
  "retracted": false
}
```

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
gitnews explain-rank evt_20260719_us_semiconductor_export_rules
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
  "id": "upd_01J3A38NG6A6",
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
id: upd_01J3A38NG6A6

data: {"event_id":"evt_20260719_us_semiconductor_export_rules","version":7}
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
  --entity "OpenAI" \
  --since 7d \
  --format json
```

### Track an event across versions

```bash
git log -p -- \
  events/2026/07/19/evt_20260719_us_semiconductor_export_rules.json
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
  --event evt_20260719_us_semiconductor_export_rules \
  --claim clm_01J3A2YHQ0A1 \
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

Yes, subject to the repository license and any separately identified source restrictions. Attribution and source-link preservation are required.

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

Code is licensed under the [Apache License 2.0](LICENSE-CODE).

Original GIT News data and summaries are licensed under [CC BY 4.0](LICENSE-DATA), except where individual records identify additional source restrictions.

Trademarks and third-party source material remain the property of their respective owners.

---

<div align="center">

## The world changes continuously.  
## The record should too.

```bash
git clone https://github.com/fl-sean03/git-news.git
```

[Read the latest](latest.md) · [Inspect the methodology](docs/METHODOLOGY.md) · [Build with the data](docs/API.md)

</div>
