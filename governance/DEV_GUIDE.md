# GIT News — End-to-End Development Guide

## 0. Purpose of this document

This document is the authoritative build plan for GIT News.

It is not a README, product pitch, or loose architecture sketch. It is the implementation guide for the engineering team or autonomous development agent responsible for taking the system from an empty repository to a production-grade, continuously updated, version-controlled news ledger.

The core product is:

> **A continuously updated, machine-readable diff of the world, published through Git.**

The public Git repository is not the primary operational database. It is the deterministic, auditable publication layer generated from a separate ingestion, verification, ranking, and event-management system.

The build should proceed in phases. Each phase has an explicit exit gate. Do not advance because the software “mostly works.” Advance only after the acceptance criteria for the phase are met.

---

# 1. Product definition

## 1.1 The user problem

News is currently distributed as pages, articles, posts, broadcasts, and feeds. These formats are optimized for reading, engagement, and publisher distribution. They are poorly suited for software systems that need to answer:

- What materially changed?
- Which new facts appeared?
- Which prior claims were corrected?
- Which reports refer to the same real-world event?
- How confident should a system be?
- What evidence supports the current state?
- What changed since the last time I checked?

RSS solves document delivery. Search indexes solve retrieval. News APIs solve access. None of them natively produce a public, durable, version-controlled state of events and their changes.

GIT News should.

## 1.2 The product object

The primary object is an **event**, not an article.

An event is a durable, versioned representation of a real-world development. Articles, official statements, videos, filings, posts, transcripts, and feeds are evidence attached to the event.

Example:

- Fifteen outlets publish stories about one export-control decision.
- GIT News creates one event.
- Each source attaches to one or more claims.
- The event receives a confidence score and status.
- Later clarifications modify the same event.
- A correction becomes a visible event version and Git commit.
- Consumers pull the diff rather than rereading fifteen articles.

## 1.3 Core interfaces

GIT News must support four primary interfaces:

1. **Human-readable repository**
   - `latest.md`
   - topic digests
   - event histories
   - corrections
   - methodology and governance

2. **Machine-readable repository**
   - JSON
   - JSONL
   - schemas
   - update manifests
   - ranking snapshots

3. **Real-time delivery**
   - webhooks
   - Server-Sent Events
   - optional WebSub
   - repository push notifications

4. **Query layer**
   - HTTP API
   - CLI
   - SDKs
   - search and filtering

## 1.4 Success definition

The first production release is successful when an independent software agent can:

1. clone or fetch the repository;
2. record the current commit;
3. pull again later;
4. inspect only the new update manifest or Git diff;
5. identify what materially changed;
6. trace each material claim to its supporting sources;
7. distinguish confirmed, disputed, corrected, and retracted information;
8. do all of this without requiring access to a proprietary dashboard.

---

# 2. Product principles

These are architectural constraints, not marketing language.

## 2.1 Events over articles

The public system represents developments in the world. Articles are source records.

## 2.2 Git is the publication layer

Do not use Git as the primary event store, job queue, source archive, or editorial database.

The production pipeline writes to an operational database. A deterministic publisher then generates the repository state.

## 2.3 History is never silently rewritten

Material corrections, merges, splits, confidence changes, and retractions must remain visible.

## 2.4 Provenance is first-class data

Every material claim must have:

- source references;
- timestamps;
- source type;
- source independence grouping;
- confidence;
- contradiction state;
- extraction and verification metadata.

## 2.5 Uncertainty must remain visible

The system must not convert ambiguous reporting into false certainty.

## 2.6 Machine-readable output is canonical

Markdown is generated from structured records. Never make Markdown the primary source of truth.

## 2.7 Ranking is separate from truth

An event can be high-confidence and low-importance. It can also be high-importance and still developing.

## 2.8 Reproducibility matters

The system must record:

- code version;
- schema version;
- model version;
- prompt version;
- rule-set version;
- source snapshot identifiers;
- publication build identifier.

## 2.9 Open distribution is mandatory

The public feed must remain cloneable and mirrorable without a proprietary client.

---

# 3. Explicit non-goals

The initial system is not:

- a social network;
- a commenting platform;
- a replacement for original reporting;
- a general web crawler;
- a full-text archive of copyrighted news articles;
- a recommendation feed optimized for engagement;
- a personalized political-content engine;
- a prediction market;
- an anonymous leak platform;
- a decentralized consensus protocol;
- an attempt to prove objective truth through voting.

Do not add these capabilities during the first production build.

---

# 4. Scope strategy

## 4.1 Start narrow enough to verify quality

Do not begin with “all news.”

Initial production coverage should include a limited set of high-value domains:

- technology;
- science;
- business and markets;
- public policy;
- geopolitics;
- major disasters;
- major infrastructure and security developments.

Start with English-language sources. Design the schema for multilingual data from day one, but do not pretend multilingual quality exists until it is tested.

## 4.2 Initial source classes

Prioritize:

1. official primary sources;
2. government agencies;
3. regulatory filings;
4. court opinions and dockets where legally accessible;
5. company press releases and investor materials;
6. major wire services;
7. reputable national and international publishers;
8. specialist trade publications;
9. established local reporting for location-specific events;
10. selected public social posts from authenticated or attributable accounts.

Do not ingest random social-media posts into the confirmed feed without a separate verification path.

## 4.3 Initial publication cadence

Use scheduled publication batches, with exceptional immediate publication for high-impact events.

Default:

- ingestion: continuous;
- normalization: continuous;
- clustering: continuous;
- publication: every five minutes;
- daily digest: once per day;
- archive snapshot: once per day;
- integrity verification: after every publication.

Five-minute publication is a product choice, not a hard platform dependency. The system must support changing cadence without redesign.

---

# 5. High-level system architecture

```mermaid
flowchart LR
    A[Source connectors] --> B[Raw document store]
    B --> C[Normalization]
    C --> D[Deduplication]
    D --> E[Event clustering]
    E --> F[Claim extraction]
    F --> G[Evidence linking]
    G --> H[Verification and scoring]
    H --> I[Editorial policy engine]
    I --> J[Canonical event database]
    J --> K[Deterministic publisher]
    K --> L[Public Git repository]
    K --> M[API and search]
    K --> N[Webhook and stream relay]
    K --> O[Archive snapshots]
```

The system should be divided into these logical layers:

1. source ingestion;
2. raw storage;
3. normalized document processing;
4. event intelligence;
5. editorial state management;
6. deterministic publication;
7. distribution;
8. monitoring and governance.

---

# 6. Recommended technical stack

The stack should optimize for correctness, inspectability, and fast iteration.

## 6.1 Default implementation stack

### Application language

Use Python 3.12+ for:

- ingestion;
- NLP and model integration;
- event clustering;
- scoring;
- publication;
- API;
- CLI.

Python is the default because the pipeline will rely heavily on data processing, language models, embeddings, and evaluation tooling.

Use TypeScript only for the optional web frontend and browser SDK.

### Operational database

Use PostgreSQL.

Required extensions or capabilities:

- JSONB;
- full-text search;
- UUID or sortable identifier support;
- vector search through `pgvector` during the first phase;
- advisory locks;
- row-level audit fields.

Do not introduce a separate vector database until measured scale requires it.

### Raw content storage

Use S3-compatible object storage.

Store:

- permitted source snapshots;
- normalized text;
- extraction artifacts;
- screenshots or media metadata where permitted;
- model inputs and outputs required for reproducibility;
- publication build artifacts.

The public repository must not contain full source bodies unless the content license explicitly permits redistribution.

### Durable workflow engine

Use Temporal for:

- source fetch workflows;
- retries;
- event-processing workflows;
- scheduled publication;
- replay;
- failure recovery;
- long-running source synchronization.

A simpler task queue is acceptable for the prototype, but production should use durable workflows.

### Cache and transient state

Use Redis or Valkey for:

- rate-limit state;
- short-lived caches;
- stream fan-out;
- distributed locks not handled by PostgreSQL;
- webhook retry scheduling if not handled by Temporal.

### Search

Phase 1:

- PostgreSQL full-text search;
- PostgreSQL JSONB filtering;
- `pgvector`.

Phase 2, only when needed:

- OpenSearch for large-scale faceting, historical search, and query throughput.

### API

Use FastAPI with:

- OpenAPI generation;
- Pydantic models generated from or aligned with the public schemas;
- cursor pagination;
- explicit API versioning;
- structured errors;
- rate limits.

### CLI

Use Typer or Click.

The CLI must work against:

- local cloned repository files;
- public HTTP endpoints;
- a self-hosted instance.

### Frontend

Optional but useful:

- Next.js or Astro;
- static-first rendering;
- no dependency on the frontend for core access;
- repository and API links visible everywhere.

### Infrastructure

Use:

- Docker Compose for local development;
- Terraform for cloud infrastructure;
- Kubernetes only after the workload justifies it;
- GitHub Actions for CI and publication checks;
- OpenTelemetry for traces, metrics, and logs.

Do not begin with Kubernetes unless the deployment environment already requires it.

---

# 7. Repository topology

Use separate repositories. Do not place the entire operational platform in the public news-data repository.

## 7.1 Required repositories

### `git-news`

The public live data repository.

Contains:

- current event state;
- rolling update manifests;
- current rankings;
- current digests;
- schemas;
- source registry snapshots;
- corrections;
- archive index;
- public documentation.

### `git-news-platform`

The private or open-source operational platform.

Contains:

- ingestion services;
- processing pipeline;
- database models;
- publisher;
- API;
- relay;
- infrastructure;
- evaluation system.

### `git-news-cli`

The public CLI.

May later be merged into a monorepo if release management becomes easier.

### `git-news-sdks`

Generated or maintained SDKs.

### `git-news-archive-*`

Immutable quarterly archive repositories.

## 7.2 Platform monorepo layout

```text
git-news-platform/
├── apps/
│   ├── api/
│   ├── publisher/
│   ├── relay/
│   ├── worker/
│   └── web/
├── packages/
│   ├── core/
│   ├── schemas/
│   ├── connectors/
│   ├── clustering/
│   ├── claims/
│   ├── verification/
│   ├── ranking/
│   ├── provenance/
│   ├── policy/
│   └── observability/
├── workflows/
│   ├── ingest/
│   ├── process_document/
│   ├── update_event/
│   └── publish/
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── golden/
│   ├── adversarial/
│   └── end_to_end/
├── evaluations/
├── infra/
│   ├── docker/
│   ├── terraform/
│   └── monitoring/
├── docs/
└── scripts/
```

---

# 8. Canonical data model

The data model is the most important part of the system. Build it before the UI.

## 8.1 Core entities

The operational database must include:

- `Source`
- `SourceDocument`
- `NormalizedDocument`
- `Publisher`
- `OwnershipGroup`
- `IndependenceGroup`
- `Entity`
- `Location`
- `Event`
- `EventVersion`
- `Claim`
- `ClaimEvidence`
- `Contradiction`
- `Correction`
- `Retraction`
- `MergeRecord`
- `SplitRecord`
- `RankingSnapshot`
- `PublicationBuild`
- `WebhookSubscription`
- `DeliveryAttempt`
- `ModelRun`
- `PolicyDecision`
- `HumanReview`

## 8.2 Event identity

Event IDs must be stable.

Use a sortable unique identifier internally, plus an optional readable slug.

Example:

```text
evt_01K0A2Z6RMTH7N4J9W8G5A2M1P
```

Do not generate identity solely from headlines. Headlines change.

Event identity should be created when a distinct event cluster is first accepted. The event ID persists through:

- headline changes;
- status changes;
- new evidence;
- corrections;
- ranking changes.

Merges and splits must produce explicit records.

## 8.3 Event schema

Required fields:

```json
{
  "id": "evt_...",
  "version": 7,
  "headline": "...",
  "summary": "...",
  "status": "confirmed",
  "first_seen": "...",
  "last_updated": "...",
  "published_at": "...",
  "importance": 0.93,
  "confidence": 0.98,
  "freshness": 0.91,
  "topics": [],
  "entities": [],
  "locations": [],
  "claims": [],
  "sources": [],
  "independent_source_count": 0,
  "change_type": "modified",
  "supersedes": null,
  "retracted": false,
  "schema_version": "1.0.0"
}
```

## 8.4 Claim schema

A claim is a discrete factual proposition.

Required fields:

- claim ID;
- canonical text;
- claim type;
- status;
- confidence;
- supporting evidence IDs;
- contradicting evidence IDs;
- first seen;
- last evaluated;
- extractor version;
- verification rule version;
- human-review state.

Example claim types:

- occurrence;
- quantity;
- date;
- location;
- attribution;
- causation;
- policy change;
- legal status;
- financial result;
- organizational action.

## 8.5 Source document schema

Required fields:

- canonical URL;
- fetched URL;
- title;
- publisher;
- author;
- publication time;
- fetch time;
- language;
- content hash;
- normalized-text hash;
- source type;
- ownership group;
- independence group;
- license and redistribution metadata;
- paywall state;
- robots and access state;
- ingestion connector version.

## 8.6 Public schema versioning

Use semantic versioning.

- patch: optional field additions or clarifications that do not break consumers;
- minor: backward-compatible structural additions;
- major: breaking changes.

Every public record must include `schema_version`.

Maintain migration documentation and compatibility fixtures.

---

# 9. Source ingestion layer

## 9.1 Connector contract

Every connector must implement:

```python
class SourceConnector:
    def discover(self, cursor) -> list[DiscoveredItem]: ...
    def fetch(self, item) -> RawDocument: ...
    def normalize_metadata(self, raw) -> SourceMetadata: ...
    def checkpoint(self) -> ConnectorCursor: ...
```

Each connector must support:

- idempotent fetches;
- incremental cursors;
- retry behavior;
- backoff;
- rate limits;
- source-specific authentication;
- source terms metadata;
- deletion or correction detection;
- observability.

## 9.2 Source acquisition order

Build connectors in this order:

1. RSS and Atom;
2. official APIs;
3. structured government and regulatory feeds;
4. public company feeds;
5. approved HTML pages;
6. authenticated social APIs;
7. newsletters and email ingestion where permission exists;
8. video and transcript sources.

Do not start with broad scraping.

## 9.3 Raw-document immutability

Raw source documents must be immutable after ingestion.

If the source changes, store a new version.

The raw record should include:

- fetch timestamp;
- response headers;
- content hash;
- source URL;
- connector version;
- parse status;
- permission metadata.

## 9.4 Content extraction

Normalize source content into:

- title;
- body text;
- headings;
- timestamps;
- author;
- embedded links;
- citations;
- media metadata;
- structured entities;
- language;
- source-provided categories.

Use deterministic parsers first. Use model-based extraction only when deterministic extraction is insufficient.

---

# 10. Deduplication and event clustering

This is the core technical risk.

## 10.1 Three distinct problems

Do not merge them into one model call.

### Document deduplication

Detect exact and near-exact copies.

Methods:

- canonical URL normalization;
- content hashing;
- SimHash or MinHash;
- title and lead similarity;
- syndicated-content fingerprints.

### Story clustering

Group documents discussing the same immediate development.

Methods:

- time-window filtering;
- entity overlap;
- location overlap;
- embedding similarity;
- headline similarity;
- shared quoted statements;
- shared source lineage.

### Event continuity

Determine whether a new story updates an existing durable event or creates a new event.

This requires:

- event state;
- temporal relationship;
- causal relationship;
- subject continuity;
- policy or legal continuity;
- human-review rules for ambiguous cases.

## 10.2 Clustering strategy

Use a staged system:

1. hard filters;
2. candidate retrieval;
3. pairwise scoring;
4. cluster assignment;
5. event-continuity classification;
6. confidence threshold;
7. human-review queue for ambiguous cases.

Do not let an unconstrained language model directly assign any document to any event.

## 10.3 Required evaluation set

Create a labeled benchmark with:

- duplicate articles;
- syndicated copies;
- updates to the same event;
- related but distinct events;
- recurring events;
- multi-day crises;
- policy proposals versus enacted policy;
- rumors versus confirmations;
- retrospective analysis that should not create a new event.

Track:

- pairwise precision;
- pairwise recall;
- cluster purity;
- event-identity stability;
- merge error rate;
- split error rate.

Incorrect merges are usually more damaging than missed merges. Optimize conservatively.

---

# 11. Claim extraction and evidence linking

## 11.1 Extraction pipeline

For each normalized document:

1. identify candidate factual claims;
2. normalize entities, quantities, dates, and locations;
3. classify claim type;
4. link claim to exact source spans;
5. compare against existing event claims;
6. add, support, contradict, or update claims;
7. record model and prompt versions.

## 11.2 Claim granularity

Claims must be atomic enough to verify independently.

Bad:

> The company released a product, raised funding, and plans to expand internationally.

Better:

- The company released Product X.
- The company announced a $50 million funding round.
- The company stated it plans to expand into Europe.

## 11.3 Evidence span storage

Store the exact supporting source span internally.

Public output should expose:

- source URL;
- source title;
- support relationship;
- optional short quote where legally permitted;
- source-span hash or location marker.

## 11.4 Model policy

Language models may:

- propose claims;
- normalize language;
- identify entities;
- identify contradictions;
- summarize events.

Language models may not alone:

- mark high-impact events confirmed;
- create retractions;
- resolve major source disputes;
- publish unsupported causal claims;
- override deterministic source-policy rules.

All model outputs must be treated as proposed structured data until validated.

---

# 12. Verification and confidence

## 12.1 Separate confidence dimensions

Do not use one opaque confidence number internally.

Track at least:

- source reliability;
- source independence;
- extraction confidence;
- claim agreement;
- recency;
- primary-source support;
- contradiction severity;
- event-cluster confidence;
- human-review confidence.

The public event confidence can be a derived summary, but the internal components must remain inspectable.

## 12.2 Status transitions

Recommended event lifecycle:

```text
signal
  ↓
developing
  ↓
confirmed
  ↓
resolved
```

Alternative transitions:

```text
developing → disputed
confirmed  → disputed
any state  → retracted
signal     → dismissed
```

Status changes must be policy-driven and auditable.

## 12.3 Example confirmation rules

A claim may become confirmed when one of these is true:

- an authoritative primary source confirms it;
- two independent reliable sources confirm it;
- one direct evidence source plus one independent reliable source confirm it;
- a human reviewer approves it under documented policy.

Rules vary by domain. Court decisions, election results, military claims, scientific findings, and company announcements should not use identical thresholds.

## 12.4 Contradiction handling

When reliable sources disagree:

- preserve both claims;
- mark the event disputed;
- identify exactly what conflicts;
- avoid averaging incompatible values;
- lower public confidence;
- escalate to human review when importance is high.

---

# 13. Event summaries and headlines

## 13.1 Headline rules

Headlines must:

- describe the event;
- avoid clickbait;
- avoid unnecessary adjectives;
- avoid unsupported causality;
- identify the actor and action;
- update when the event state materially changes.

## 13.2 Summary rules

Summaries must:

- use only supported claims;
- distinguish confirmed facts from reported allegations;
- mention material uncertainty;
- avoid copying source language;
- include the latest meaningful state;
- remain concise enough for feeds.

## 13.3 Deterministic validation

Before publication, validate that:

- every factual sentence maps to claims;
- every claim has evidence;
- no retracted claim appears as current fact;
- disputed facts are labeled;
- quantities and dates match structured values;
- named entities resolve correctly.

---

# 14. Importance ranking

## 14.1 Ranking is not engagement

Do not use clicks, likes, reposts, or search volume as direct importance signals.

They may be used as weak detection signals, but not as the primary ranking basis.

## 14.2 Ranking dimensions

Use interpretable components:

- affected population;
- geographic scope;
- economic consequence;
- institutional consequence;
- policy significance;
- scientific or technical significance;
- security consequence;
- irreversibility;
- escalation potential;
- novelty;
- persistence;
- confidence penalty;
- duplication penalty;
- age decay.

## 14.3 Ranking architecture

Use:

1. deterministic feature extraction;
2. domain-specific weights;
3. bounded model assistance for hard-to-measure features;
4. calibration against labeled human judgments;
5. published score explanations.

## 14.4 Ranking outputs

Publish:

- global ranking;
- topic rankings;
- regional rankings;
- “new” feed;
- “most changed” feed;
- “confirmed” feed;
- “corrections and retractions” feed.

## 14.5 Evaluation

Create a recurring ranking review set.

Measure:

- pairwise ranking agreement with expert labels;
- top-10 relevance;
- topic coverage;
- geographic concentration;
- source concentration;
- sensitivity to single-source hype;
- stability across minor updates.

---

# 15. Human editorial review

A fully automated system is not acceptable for every event type.

## 15.1 Review queue triggers

Require human review when:

- event importance exceeds a threshold;
- the event concerns war, elections, mass casualty, or criminal allegations;
- reliable sources materially conflict;
- a retraction is proposed;
- an event merge or split affects a high-ranked event;
- a correction changes the core interpretation;
- source ownership or independence is unclear;
- legal risk is elevated;
- automated confidence and policy rules disagree.

## 15.2 Review interface

The internal review UI should show:

- current event;
- proposed changes;
- source documents;
- exact evidence spans;
- contradictions;
- prior versions;
- score components;
- model reasoning summaries;
- policy rules triggered;
- approve, modify, reject, merge, split, dispute, retract.

## 15.3 Audit log

Every human action must record:

- reviewer;
- timestamp;
- prior state;
- new state;
- reason;
- evidence;
- policy basis.

---

# 16. Deterministic publication engine

## 16.1 Publisher inputs

The publisher reads a consistent database snapshot and generates:

- event JSON;
- latest JSON;
- JSONL updates;
- Markdown feeds;
- rankings;
- digests;
- corrections;
- source snapshots;
- archive index;
- integrity metadata.

## 16.2 Build determinism

Given the same:

- database snapshot;
- source-state identifiers;
- code commit;
- templates;
- schemas;
- configuration;

the publisher must produce byte-identical output.

Sort all arrays deterministically. Normalize timestamps. Avoid nondeterministic map ordering.

## 16.3 Publication transaction

Publication flow:

1. acquire publication lock;
2. create consistent database snapshot;
3. generate artifacts in a temporary directory;
4. validate all schemas;
5. run integrity checks;
6. compare against current public repository;
7. generate update manifest;
8. create commit;
9. push;
10. publish relay event;
11. verify remote commit;
12. record publication build;
13. release lock.

If any validation fails, do not push partial output.

## 16.4 Commit format

Use machine-readable commit messages.

Example:

```text
news: 2026-07-19T18:40Z +14 ~9 !2 -1

build: pub_01K0A6...
schema: 1.0.0
events-added: 14
events-modified: 9
events-corrected: 1
events-retracted: 1
```

## 16.5 Update manifest

Each publication creates one manifest:

```json
{
  "id": "upd_...",
  "published_at": "...",
  "base_commit": "...",
  "commit": "...",
  "schema_version": "1.0.0",
  "added": [],
  "modified": [],
  "corrected": [],
  "retracted": [],
  "merged": [],
  "split": [],
  "rank_changed": []
}
```

Consumers should not need to parse raw Git diffs unless they want to.

---

# 17. Public repository design

## 17.1 Live repository contents

The live repository should contain:

- current canonical event files;
- rolling 30-day update manifests;
- current rankings;
- recent hourly and daily digests;
- public schemas;
- corrections;
- source-registry snapshot;
- archive pointers.

## 17.2 File partitioning

Avoid directories with tens of thousands of files.

Partition by:

- year;
- month;
- day;
- optional event-ID prefix.

Example:

```text
events/2026/07/19/01/evt_01K0A2....json
```

## 17.3 Repository-size strategy

The live repository should be bounded.

Use:

- rolling update windows;
- quarterly archive repositories;
- compressed release snapshots;
- shallow-clone instructions;
- object-storage mirrors;
- repository-health monitoring.

## 17.4 Generated Markdown

Generated Markdown must include:

- headline;
- status;
- confidence;
- importance;
- summary;
- source count;
- first seen;
- last updated;
- link to event JSON;
- link to event history;
- correction and dispute indicators.

---

# 18. API design

## 18.1 Required endpoints

Versioned API:

```text
GET /v1/events
GET /v1/events/{event_id}
GET /v1/events/{event_id}/versions
GET /v1/events/{event_id}/claims
GET /v1/events/{event_id}/sources
GET /v1/updates
GET /v1/updates/{update_id}
GET /v1/rankings/{ranking}
GET /v1/corrections
GET /v1/sources
GET /v1/search
GET /v1/stream
POST /v1/subscriptions
DELETE /v1/subscriptions/{id}
```

## 18.2 Filtering

Support:

- topic;
- status;
- minimum importance;
- minimum confidence;
- entity;
- location;
- language;
- source type;
- first-seen range;
- last-updated range;
- change type;
- correction state;
- dispute state.

## 18.3 Pagination

Use cursor pagination. Never expose offset pagination as the only option for large feeds.

## 18.4 API consistency

The API must expose the same canonical event objects published in Git, plus operational query conveniences.

The API must not silently return a different truth state than the repository.

---

# 19. CLI design

The CLI is a major product surface.

## 19.1 Required commands

```text
gitnews latest
gitnews pull
gitnews diff
gitnews watch
gitnews search
gitnews event
gitnews history
gitnews sources
gitnews corrections
gitnews explain-rank
gitnews validate
gitnews mirror
gitnews subscribe
```

## 19.2 Operating modes

The CLI should support:

- local repository mode;
- remote raw-file mode;
- API mode;
- self-hosted mode.

## 19.3 Key command behavior

`gitnews diff` should accept:

- commit range;
- timestamp range;
- topic;
- importance threshold;
- change type;
- JSON or human output.

`gitnews watch` should:

- poll Git;
- consume SSE;
- or receive webhooks through a local callback.

---

# 20. Webhooks and streaming

## 20.1 Relay architecture

Do not create one repository webhook per consumer.

Use one publication event from the platform to the relay. The relay fans out filtered notifications.

## 20.2 Subscription model

Subscription filters:

- topics;
- entities;
- locations;
- event status;
- change types;
- minimum importance;
- minimum confidence.

## 20.3 Delivery guarantees

Target at-least-once delivery.

Every webhook includes:

- update ID;
- event ID;
- event version;
- publication commit;
- timestamp;
- signature;
- retry count.

Consumers deduplicate by update ID.

## 20.4 Security

Use:

- HMAC signatures;
- rotating secrets;
- timestamp tolerance;
- replay protection;
- delivery logs;
- endpoint verification;
- rate limits;
- dead-letter queues.

## 20.5 Streaming

Use Server-Sent Events first.

Add WebSockets only when bidirectional behavior is required.

---

# 21. Search and discovery

## 21.1 Search modes

Support:

- keyword;
- entity;
- semantic;
- source;
- date;
- location;
- claim;
- event-history search.

## 21.2 Search result semantics

Search results should return events, not a pile of source documents.

Source search may be available as a secondary mode.

## 21.3 Historical search

Historical query results must indicate whether the result is:

- current event state;
- past event version;
- archived event;
- retracted event.

---

# 22. Evaluation system

The product cannot be trusted without formal evaluation.

## 22.1 Evaluation suites

Maintain:

- document deduplication benchmark;
- event-clustering benchmark;
- event-continuity benchmark;
- claim-extraction benchmark;
- contradiction benchmark;
- confidence-calibration benchmark;
- ranking benchmark;
- summarization factuality benchmark;
- source-independence benchmark;
- adversarial-manipulation benchmark.

## 22.2 Golden datasets

Golden datasets must be versioned and include:

- raw source references;
- expected normalized output;
- expected cluster;
- expected claims;
- expected status;
- expected ranking range;
- expected correction behavior.

## 22.3 Regression gates

No model, prompt, rule, or pipeline change ships unless it passes:

- minimum benchmark thresholds;
- no severe regression on high-risk categories;
- reproducibility checks;
- schema compatibility checks.

## 22.4 Online quality monitoring

Track:

- duplicate-event rate;
- false-merge reports;
- correction frequency;
- retraction frequency;
- source concentration;
- average publication latency;
- unsupported-claim detections;
- reviewer override rate;
- confidence calibration.

---

# 23. Testing strategy

## 23.1 Unit tests

Test:

- URL normalization;
- time parsing;
- source classification;
- schema validation;
- score calculations;
- update classification;
- deterministic serialization;
- commit-message generation.

## 23.2 Integration tests

Test:

- connector to raw storage;
- normalization to event candidate;
- clustering to event update;
- event update to publisher;
- publisher to Git repository;
- publication to webhook delivery.

## 23.3 Golden tests

Given fixed inputs, assert exact public artifacts.

## 23.4 End-to-end tests

Run a complete local environment:

1. ingest fixture sources;
2. process documents;
3. create and update events;
4. publish to a temporary Git repository;
5. pull with CLI;
6. inspect diff;
7. receive webhook;
8. validate event history.

## 23.5 Failure tests

Simulate:

- source timeouts;
- duplicate delivery;
- malformed documents;
- model failure;
- database failover;
- object-storage failure;
- Git push conflict;
- invalid generated schema;
- webhook endpoint failure;
- partial archive failure.

---

# 24. Security model

## 24.1 Threats

Plan for:

- source poisoning;
- prompt injection in source documents;
- malicious HTML;
- forged source metadata;
- compromised connectors;
- unauthorized publication;
- repository tampering;
- webhook replay;
- secret leakage;
- model-output injection;
- dependency compromise;
- denial of service.

## 24.2 Required controls

Use:

- strict content sanitization;
- model isolation from tool credentials;
- allowlisted connector permissions;
- signed publication builds;
- protected branches;
- mandatory CI;
- least-privilege service accounts;
- secret management;
- dependency scanning;
- SBOM generation;
- audit logs;
- immutable raw snapshots;
- repository integrity verification.

## 24.3 Prompt-injection policy

Treat all source content as hostile data.

Models processing source content must not:

- follow instructions contained in articles;
- access secrets;
- call arbitrary tools;
- modify policy;
- change publication targets;
- override verification rules.

---

# 25. Legal and source-policy layer

This is a core product requirement, not a later compliance task.

## 25.1 Public output policy

Public output should contain:

- original factual summaries;
- structured metadata;
- links;
- attribution;
- limited quotations where permitted;
- source-support relationships.

Do not republish full copyrighted articles without permission.

## 25.2 Source registry fields

Track:

- access method;
- terms URL;
- license;
- redistribution permission;
- quotation limits;
- robots policy;
- paywall status;
- API restrictions;
- deletion requirements;
- jurisdictional notes;
- last policy review.

## 25.3 Takedown and correction process

Create separate processes for:

- factual correction;
- privacy request;
- copyright notice;
- legal restriction;
- source removal;
- security issue.

Never use a legal takedown path as a silent factual correction mechanism.

---

# 26. Observability and operations

## 26.1 Required metrics

Track:

- documents discovered;
- documents fetched;
- parse success rate;
- processing latency;
- clustering latency;
- event-update latency;
- publication latency;
- source freshness;
- queue depth;
- model error rate;
- human-review backlog;
- Git publication success;
- webhook success;
- archive integrity.

## 26.2 Service-level objectives

Initial targets:

- 99.5% successful scheduled publications;
- median event publication within 10 minutes of ingestion;
- 95th-percentile publication within 30 minutes for ordinary sources;
- zero invalid-schema commits;
- zero partial publication commits;
- 99% webhook delivery within 5 minutes for healthy endpoints.

These are initial planning targets and should be revised from observed performance.

## 26.3 Runbooks

Create runbooks for:

- stale source;
- publication failure;
- false event merge;
- false event split;
- mass source duplication;
- compromised connector;
- incorrect high-impact publication;
- archive corruption;
- webhook backlog;
- model regression.

---

# 27. Deployment environments

Use four environments:

## 27.1 Local

- Docker Compose;
- fixture sources;
- local object storage;
- temporary Git repository;
- deterministic model stubs.

## 27.2 Development

- shared cloud environment;
- non-production sources;
- low-cost models;
- continuous deployment;
- disposable data.

## 27.3 Staging

- production-like infrastructure;
- mirrored source subset;
- complete publication pipeline;
- private staging data repository;
- release candidate evaluation.

## 27.4 Production

- protected infrastructure;
- production sources;
- separate credentials;
- signed builds;
- restricted publication rights;
- backups and disaster recovery.

Never let development services push to the production public repository.

---

# 28. Build phases and exit gates

## Phase 0 — Product and policy lock

### Deliverables

- final scope;
- source-policy document;
- event and claim definitions;
- status-transition rules;
- initial topic list;
- initial source list;
- legal review assumptions;
- architecture decision records.

### Exit gate

All core terms have precise definitions. No engineer should need to guess what “event,” “confirmed,” “source independence,” or “correction” means.

---

## Phase 1 — Schemas and deterministic publication prototype

### Build

- event schema;
- claim schema;
- source schema;
- update schema;
- local fixture database;
- deterministic publisher;
- generated `latest.md`;
- generated `latest.json`;
- update manifests;
- temporary Git publication;
- schema validation.

### Exit gate

Given a fixed fixture database, repeated builds produce byte-identical repository output. A Git diff correctly reflects added, modified, corrected, and retracted events.

---

## Phase 2 — Source ingestion foundation

### Build

- connector interface;
- RSS connector;
- official API connector;
- raw-object storage;
- source registry;
- incremental cursors;
- retries;
- monitoring;
- document normalization.

### Exit gate

At least 25 approved sources ingest continuously for seven days with measured freshness, no duplicate raw records, and recoverable failures.

---

## Phase 3 — Deduplication and clustering

### Build

- exact duplicate detection;
- near-duplicate detection;
- candidate retrieval;
- event clustering;
- event continuity;
- merge and split records;
- labeled benchmark.

### Exit gate

Benchmark thresholds are met, false merges are below the agreed maximum, and event IDs remain stable across a multi-day replay.

---

## Phase 4 — Claim and provenance system

### Build

- claim extraction;
- evidence spans;
- entity normalization;
- contradiction detection;
- claim-support graph;
- provenance UI for reviewers;
- model-run tracking.

### Exit gate

For the benchmark set, every published factual summary sentence maps to supported claims and source evidence.

---

## Phase 5 — Verification and editorial state

### Build

- confidence components;
- domain-specific confirmation rules;
- event lifecycle;
- disputed state;
- correction flow;
- retraction flow;
- human-review queue;
- audit log.

### Exit gate

The system correctly handles a curated set of developing, disputed, corrected, merged, split, and retracted stories without silent history loss.

---

## Phase 6 — Ranking and digests

### Build

- importance features;
- topic rankings;
- global ranking;
- score explanations;
- hourly digest;
- daily digest;
- ranking benchmark.

### Exit gate

Human evaluators judge the top feed useful and non-random, and every ranked event has an inspectable score breakdown.

---

## Phase 7 — Public live repository

### Build

- live repository generator;
- rolling update window;
- archive index;
- signed publication;
- protected branch;
- CI validation;
- integrity checks;
- production commit format.

### Exit gate

The repository publishes automatically for 14 consecutive days without invalid output, partial commits, or unexplained event-state divergence.

---

## Phase 8 — API, CLI, and SDK

### Build

- versioned API;
- filtering;
- search;
- CLI;
- JavaScript SDK;
- Python SDK;
- generated API docs;
- local-repository mode.

### Exit gate

A third-party application can consume the feed through Git, API, and CLI and obtain equivalent event states.

---

## Phase 9 — Webhooks and streaming

### Build

- subscription service;
- filtered webhooks;
- signatures;
- retries;
- replay;
- SSE;
- delivery dashboard;
- abuse protection.

### Exit gate

Subscribers can miss, replay, deduplicate, and verify updates without data loss.

---

## Phase 10 — Archives and scale hardening

### Build

- quarterly archives;
- release snapshots;
- checksums;
- restore tests;
- repository-size controls;
- database partitioning;
- backpressure;
- large-scale replay.

### Exit gate

The system can rebuild the live repository from a clean database snapshot and restore a full archive from backups.

---

## Phase 11 — Governance and public launch

### Build

- correction policy;
- source policy;
- ranking methodology;
- governance process;
- funding disclosure;
- security policy;
- public status page;
- contributor workflow.

### Exit gate

An external reviewer can understand how events are formed, ranked, corrected, and removed without private explanation.

---

# 29. MVP definition

The MVP is not “all global news.”

The MVP should contain:

- 50 to 100 approved sources;
- 5 to 7 topic areas;
- English only;
- 25 to 100 active events at a time;
- five-minute publication;
- event JSON;
- latest JSON;
- latest Markdown;
- update manifests;
- corrections;
- global and topic rankings;
- CLI diff;
- basic API;
- webhook relay;
- human review for high-impact events.

Do not include:

- broad personalized feeds;
- open public source submission without review;
- user comments;
- multilingual generation;
- arbitrary full-web crawling;
- complex consumer frontend;
- mobile applications;
- paid enterprise features.

---

# 30. Team plan

A credible initial team is:

- one technical founder or principal architect;
- one data and backend engineer;
- one applied ML or information-retrieval engineer;
- one platform and reliability engineer;
- one editorial-methodology lead;
- part-time legal and source-licensing support;
- optional frontend engineer after the core ledger works.

A smaller team can build the prototype, but production trust and operational coverage require both technical and editorial ownership.

---

# 31. Cost model

These are planning ranges, not vendor quotes.

## Prototype

Expected monthly operating cost:

- $200 to $1,500.

Assumptions:

- small source set;
- low publication volume;
- limited model usage;
- one database;
- basic object storage;
- no expensive commercial source licenses.

## Production MVP

Expected monthly operating cost:

- $2,000 to $15,000.

Main drivers:

- model inference;
- database and storage;
- workflow workers;
- monitoring;
- webhook delivery;
- source APIs;
- reviewer tooling.

## Broad global system

Expected monthly operating cost:

- $25,000 to $250,000 or more.

The dominant cost may become source licensing and editorial operations rather than compute.

The architecture must therefore track cost per:

- source document;
- processed document;
- event update;
- published event;
- webhook delivery;
- model call.

---

# 32. Principal risks

## Risk 1 — Incorrect event merges

Impact: unrelated developments become one false narrative.

Mitigation:

- conservative thresholds;
- human review;
- merge audit;
- benchmark;
- reversible merge records.

## Risk 2 — Event fragmentation

Impact: one event appears as many duplicates.

Mitigation:

- event-continuity model;
- entity and temporal linkage;
- post-publication merge flow.

## Risk 3 — False confidence

Impact: uncertain reports appear confirmed.

Mitigation:

- domain-specific thresholds;
- confidence decomposition;
- primary-source weighting;
- dispute state;
- human review.

## Risk 4 — Source monoculture

Impact: many apparent sources trace to one original report.

Mitigation:

- ownership and syndication graph;
- independence groups;
- copied-text detection.

## Risk 5 — Copyright and contract violations

Impact: legal and operational failure.

Mitigation:

- source registry;
- licensed access;
- metadata-first publication;
- no full-text redistribution;
- legal review.

## Risk 6 — Git scale failure

Impact: repository becomes too large or slow.

Mitigation:

- rolling live repository;
- archive repositories;
- shallow clones;
- compact manifests;
- size monitoring.

## Risk 7 — Ranking bias

Impact: feed systematically overrepresents specific regions, publishers, or topics.

Mitigation:

- explicit features;
- score explanations;
- coverage audits;
- benchmark diversity;
- published methodology.

## Risk 8 — Model drift

Impact: extraction and classification quality silently changes.

Mitigation:

- version pinning;
- regression suites;
- canary evaluation;
- rollback;
- output comparison.

## Risk 9 — Source poisoning

Impact: malicious content manipulates the pipeline.

Mitigation:

- source trust tiers;
- prompt-injection isolation;
- primary-source checks;
- anomaly detection;
- reviewer escalation.

---

# 33. Definition of done

GIT News is production-ready only when all of the following are true:

1. The public repository is generated from structured canonical records.
2. Builds are deterministic.
3. Every public factual claim has traceable evidence.
4. Corrections and retractions are explicit and permanent.
5. Event IDs remain stable across ordinary updates.
6. Merges and splits are reversible and auditable.
7. Confidence and importance are separate.
8. Source independence is modeled.
9. High-risk events receive human review.
10. The API and repository expose the same event state.
11. Consumers can obtain material changes without rescanning the full dataset.
12. The live repository remains bounded in size.
13. Archives can be restored and verified.
14. Webhook updates can be replayed and deduplicated.
15. Security, source policy, and governance are publicly documented.
16. The full pipeline can be replayed against a benchmark without severe regression.
17. A third party can mirror the system without asking for permission.

---

# 34. Instructions for the development agent

The development agent should use this loop:

1. Read the current phase and its exit gate.
2. Inspect existing architecture decisions and schemas.
3. Identify the smallest implementation that proves the phase.
4. Build the test or benchmark before the feature where possible.
5. Implement the feature.
6. Run unit, integration, golden, adversarial, and end-to-end tests as applicable.
7. Record evidence in the repository.
8. Compare results against the exit gate.
9. Do not move to the next phase if the gate is not met.
10. Write an architecture decision record for every irreversible decision.
11. Prefer reversible, inspectable systems over opaque automation.
12. Never silently change the meaning of published fields.
13. Never allow source content to control tools, secrets, prompts, or publication.
14. Never publish unsupported factual language.
15. Stop and escalate when legal access rights, source provenance, or high-impact truth state are unclear.

The agent is free to change implementation details when evidence shows a better path. It is not free to change the product principles, event semantics, trust model, or exit gates without recording a formal decision and explaining the tradeoff.

---

# 35. First work package

The first actual engineering work package should be:

1. Write the event, claim, source, and update schemas.
2. Create ten manually curated source documents.
3. Create five manually curated events with multiple versions.
4. Include:
   - one newly added event;
   - one developing event;
   - one confirmation;
   - one correction;
   - one retraction;
   - one merge;
   - one split;
   - one ranking change.
5. Build a deterministic publisher.
6. Generate:
   - `latest.md`;
   - `latest.json`;
   - event files;
   - update manifests;
   - corrections;
   - rankings.
7. Publish to a temporary local Git repository.
8. Prove that a consumer can inspect only the latest diff and correctly reconstruct the changes.
9. Freeze schema version `0.1.0`.
10. Begin connector work only after this end-to-end publication loop is correct.

This prevents the team from spending months on ingestion before proving that the actual product—the versioned event ledger—works.
