# Data model

The prose companion to [`schema/`](../schema/). Where this document and the JSON Schema disagree,
the schema is the machine-enforced contract and this document is the bug.

> **Status: partially implemented.** The schemas, identifiers, canonical serialization, and
> publication rules described here exist. No live data is published against them. Every artifact
> produced today carries `"data_status": "fixture"` and describes invented entities.
> See [STATUS.md](../STATUS.md).

Schema version: **0.1.0**. Frozen. Changing it is a governance act — see
[§21](#21-schema-versioning).

---

## 1. What the model is for

GIT News distributes state changes, not documents. Three consequences shape every decision below.

**The event is the object; the article is evidence.** Ten reports of one development produce one
event with ten source documents, not ten stories. Everything about an event that a consumer might
want to audit — who said it, when, whether anyone disagreed — hangs off that single object.

**The diff is the product.** A file rewritten on every build carries no signal. So the durable
records hold only time-independent facts, and everything that decays with wall-clock time is
quarantined in artifacts regenerated wholesale
([ADR-0006](../governance/decisions/ADR-0006-freshness-removed-from-event.md)).

**Bytes are the contract.** Two builds from the same inputs must produce identical files, or the
diff cannot be trusted. Hence canonical JSON, quantized scores, and a declared total sort order for
every published array.

---

## 2. Object map

```text
Publisher (registry entity)          sources/registry.json           pub_*
   │  1..n
   ▼
SourceDocument ──► EmbeddedSource    inside the event's sources[]     src_*
   │
   │  referenced by
   ▼
Evidence edge  ──────────────►  Claim  ──────────────►  Event
 {source_id, stance, …}                 claims[]         evt_*
                                        clm_*

Event ──► EventSummary  ──► latest.json · latest.jsonl · latest.md
Event ──► RankingEntry  ──► rankings/<profile>.json
Event ──► manifest entry ──► updates/YYYY/MM/DD/HHMM.jsonl            upd_*
Event ──► Correction    ──► corrections/YYYY-MM.jsonl                 cor_*
```

Nine schemas make up the public contract:

| Schema | Describes |
|---|---|
| [`common.defs.json`](../schema/common.defs.json) | Shared types and every enum. Single source of truth |
| [`event.schema.json`](../schema/event.schema.json) | The canonical event record |
| [`claim.schema.json`](../schema/claim.schema.json) | `EmbeddedClaim` and `Evidence` |
| [`source.schema.json`](../schema/source.schema.json) | `EmbeddedSource` and the full `SourceDocument` |
| [`latest.schema.json`](../schema/latest.schema.json) | `latest.json` and `EventSummary` |
| [`update.schema.json`](../schema/update.schema.json) | The update manifest |
| [`ranking.schema.json`](../schema/ranking.schema.json) | `rankings/<profile>.json` |
| [`correction.schema.json`](../schema/correction.schema.json) | Correction and retraction records |
| [`source-registry.schema.json`](../schema/source-registry.schema.json) | `sources/registry.json` |

Claims, source documents, evidence edges, and entities are not free-standing files. They exist
inside the event record.

---

## 3. Identity

Every identifier is a **prefixed ULID**: a namespace prefix, an underscore, and 26 Crockford
base32 characters.

```text
evt_01K0A2Z6RMTH7N4J9W8G5A2M1P
^^^ ^^^^^^^^^^^^^^^^^^^^^^^^^^
 │            └─ 48-bit millisecond timestamp + 80 bits entropy
 └─ namespace
```

Regex: `^(evt|clm|src|pub|upd|bld|cor)_[0-9A-HJKMNP-TV-Z]{26}$`

| Prefix | Namespace |
|---|---|
| `evt_` | Event |
| `clm_` | Claim |
| `src_` | Source document |
| `pub_` | Publisher (registry entity) |
| `upd_` | Update manifest |
| `bld_` | Publication build |
| `cor_` | Correction record |

The alphabet omits `I`, `L`, `O`, and `U` so identifiers survive being read aloud or retyped.
ULIDs sort lexicographically in creation order, which is why `id` ascending is a usable stable
sort key throughout this document.

**Identity is never derived from content.** A headline is a hypothesis; it changes as reporting
improves. An event that is renamed, merged, corrected, or retracted keeps its ID for its whole
life. An event may carry an optional `slug` — a human-friendly, non-identifying, non-unique label
that is safe to change and must never be used as a key.

> The README's example uses `evt_20260719_us_semiconductor_export_rules`. That form predates the
> identifier decision and is not valid under this model. ULIDs are authoritative; a string like
> `meridia-export-licensing-revision` belongs in `slug`.
> ([ADR-0003](../governance/decisions/ADR-0003-prefixed-ulid-identity.md).)

Correction records use a `cor_` prefix, and the platform reserves `doc_` for the private document
store. Neither appears in an event record under schema 0.1.0.

---

## 4. Time

One timestamp format exists in this system:

```text
2026-07-19T18:40:03Z
```

RFC 3339, UTC, `Z` suffix, **second precision, no fractional part**. Regex, enforced in
`common.defs.json`:

```text
^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$
```

No local offsets, no naive datetimes, no milliseconds. Sub-second precision is never editorially
meaningful for a news event, and admitting it would let two builds that mean the same instant
produce different bytes.

---

## 5. The event object

The canonical record. One file per event, at a path derived from `first_seen`.

```json
{
  "$schema": "../../../../schema/event.schema.json",
  "schema_version": "0.1.0",
  "data_status": "fixture",

  "id": "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P",
  "version": 7,
  "slug": "meridia-export-licensing-revision",

  "headline": "Meridia revises export licensing for precision machining equipment",
  "summary": "The Meridian Ministry of Trade published a revision to export licensing ...",
  "status": "confirmed",
  "language": "en",

  "first_seen": "2026-07-19T15:20:00Z",
  "last_updated": "2026-07-19T15:30:00Z",
  "published_at": "2026-07-19T19:00:00Z",

  "importance": 0.6,
  "confidence": 0.91,

  "topics": ["business", "politics"],
  "locations": ["XB"],
  "entities": [
    { "id": "org_meridian_ministry_of_trade", "name": "Meridian Ministry of Trade", "type": "organization" }
  ],

  "claims": [ /* §6 */ ],
  "sources": [ /* §8 */ ],

  "independent_source_count": 3,
  "last_change_type": "confirmed",
  "supersedes": null,
  "superseded_by": null,
  "merged_from": [],
  "split_into": [],

  "ranking_hints": { /* §5.3 */ },
  "provenance": { /* §11 */ }
}
```

### 5.1 Required fields

Eighteen. A record missing any of these does not validate and cannot be committed.

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `SchemaVersion` | Schema this record validates against. `"0.1.0"`. |
| `data_status` | enum | `fixture` or `live`. Never absent — an unlabelled synthetic record is the failure mode this field exists to prevent. |
| `id` | `evt_` ULID | Permanent identity. Never changes, never reused. |
| `version` | integer ≥ 1 | Revision counter. Increments on every **material** change. `metadata_only` changes do not increment it — a version bump that meant nothing would break every consumer using it for idempotency. |
| `headline` | string, 1–300 | Declarative sentence describing what happened. Bounded because source-derived text is hostile input. |
| `summary` | string, 1–2000 | Original prose written by the system, not copied from a source. |
| `status` | `EventStatus` | Lifecycle state. See [§12.1](#121-event-status). Transitions are constrained — see [METHODOLOGY.md](METHODOLOGY.md). |
| `first_seen` | `Timestamp` | When this event entered the ledger. **Immutable** — it determines the file path, and a path that moves breaks every consumer's diff. |
| `last_updated` | `Timestamp` | When the event last changed materially. The durable time signal; freshness is derived from it at render time. |
| `importance` | `Score` | Time-**independent** consequence score, `[0,1]`. See [RANKING.md](RANKING.md). |
| `confidence` | `Score` | Belief that the core claims hold, `[0,1]`. Derived — see [§13](#13-derived-fields). |
| `topics` | `Topic[]`, ≥ 1 | Controlled vocabulary, unique. At least one is required: topics select ranking profiles and route subscriptions, so a topicless event would be absent from every filtered feed while still sitting in the ledger. |
| `locations` | `Iso3166[]` | ISO 3166-1 alpha-2 or 3166-2 codes **only**. May be empty — an event can be genuinely non-geographic. |
| `entities` | `Entity[]` | Named participants. May be empty; an empty array is honest where a fabricated entity would not be. |
| `claims` | `EmbeddedClaim[]` | May be empty. A `signal` can exist before extraction has produced anything assertable. |
| `sources` | `EmbeddedSource[]`, ≥ 1 | At least one. An event with no evidence is an assertion, and this system does not publish assertions. |
| `independent_source_count` | `Count` | Derived, never authored. See [§13](#13-derived-fields). |
| `provenance` | `Provenance` | How this record was produced. See [§11](#11-provenance). |

### 5.2 Optional fields

| Field | Type | Meaning |
|---|---|---|
| `$schema` | string | Editor hint. Permitted because the README's canonical example carries one. |
| `slug` | `Slug` | Non-identifying human handle. May change freely. Never a key. |
| `language` | `LanguageTag` | BCP 47 tag of `headline` and `summary`. |
| `published_at` | `Timestamp` | `build_time` of the build that wrote this revision. Distinct from `last_updated`: a batch can publish a change that happened earlier. |
| `last_change_type` | `ChangeType` | Cached copy of the most recent transition, for consumers reading one event file. The manifest is authoritative ([ADR-0007](../governance/decisions/ADR-0007-change-type-in-manifest.md)). |
| `supersedes` | `evt_` ULID \| null | The event this one replaced. Explicit null rather than an omitted key, so object shape stays constant. |
| `superseded_by` | `evt_` ULID \| null | The event that replaced this one. A superseded event is never deleted. |
| `merged_from` | `evt_` ULID[] | Events consolidated into this one. They keep their IDs and point back via `superseded_by`. |
| `split_into` | `evt_` ULID[] | Events this one was separated into. |
| `resolution_note` | string | Why the event reached `resolved`, `dismissed`, or `retracted`. Present on terminal states so the record explains its own ending. |
| `ranking_hints` | `RankingHints` | The feature vector the event was scored on. See [§5.3](#53-ranking-hints). |

### 5.3 Ranking hints

The raw, time-independent feature vector cached on the event, so `explain-rank` can reconstruct a
score from the event file alone.

```json
"ranking_hints": {
  "affected_population": 0.62,
  "economic_consequence": 0.88,
  "institutional_consequence": 0.91,
  "security_consequence": 0.4,
  "policy_significance": 0.86,
  "geographic_scope": 0.55,
  "irreversibility": 0.35,
  "escalation_potential": 0.45,
  "scientific_significance": 0.1,
  "novelty": 0.78,
  "persistence": 0.6,
  "duplication_ratio": 0.2
}
```

The eleven ranking features plus `duplication_ratio`. **Partial by design**: a feature the
extractor could not determine is omitted rather than written as `0`, because a guessed zero is
indistinguishable from a measured zero and would silently depress importance.

It contains no time-dependent term. `freshness` is computed at render time and lives only in
rankings.

### 5.4 Fields the README shows that do not exist

| README field | Where it went |
|---|---|
| `freshness` | `rankings/*.json`. It decays with wall-clock time and cannot live on a durable record ([ADR-0006](../governance/decisions/ADR-0006-freshness-removed-from-event.md)) |
| `change_type` | The update manifest. `last_change_type` is a cached copy ([ADR-0007](../governance/decisions/ADR-0007-change-type-in-manifest.md)) |
| `retracted: bool` | Deleted. `status: "retracted"` is the single representation ([ADR-0008](../governance/decisions/ADR-0008-retracted-boolean-removed.md)) |
| `visibility` | Not in schema 0.1.0. There is no restricted-visibility mechanism yet |

---

## 6. Claims

A claim is one discrete factual assertion that could, in principle, be checked. "Licensing
requirements were expanded for specified equipment" is a claim. "The revision is controversial"
is not.

```json
{
  "id": "clm_01K0A2Z6RMTH7N4J9W8G5A2M2Q",
  "text": "Export licences are now required for five-axis machining centres.",
  "claim_type": "policy_change",
  "status": "verified",
  "confidence": 0.94,
  "core": true,
  "human_reviewed": false,
  "first_seen": "2026-07-19T15:20:00Z",
  "last_evaluated": "2026-07-19T15:30:00Z",
  "ruleset_version": "confirmation-v1",
  "extractor_version": "0.1.0",
  "evidence": [ /* §7 */ ]
}
```

All twelve fields are required.

| Field | Type | Meaning |
|---|---|---|
| `id` | `clm_` ULID | Permanent identity, preserved across event merges. |
| `text` | string | The assertion, in the system's own words. |
| `claim_type` | `ClaimType` | What kind of assertion this is. See [§12.3](#123-claim-type). |
| `status` | `ClaimStatus` | See [§12.2](#122-claim-status). |
| `confidence` | `Score` | `[0,1]`. |
| `core` | boolean | Whether the claim is load-bearing for the event's status. Only core claims drive event status and confidence, so marking a peripheral detail `core` would hold an event out of `confirmed`. |
| `human_reviewed` | boolean | True only for claims verified under rule R4. Kept separate from `status` because "a human approved this" and "the automated rules cleared this" are different warrants. |
| `first_seen` | `Timestamp` | When the claim entered the event. |
| `last_evaluated` | `Timestamp` | When the ruleset last ran against it. Distinct from the event's `last_updated`: re-evaluating and finding nothing changed is not a material change and must not rewrite the event. |
| `ruleset_version` | `VersionString` | Which confirmation ruleset produced this status, so it can be re-derived and audited. |
| `extractor_version` | `VersionString` | Which extractor produced the claim. Per claim, not per event — an event accumulates claims across many builds, and attributing all of them to the latest extractor would be false. |
| `evidence` | `Evidence[]` | Directed edges to source documents. |

**Why `core` exists.** An event about an earthquake stops being that event if the earthquake claim
falls; it does not stop being that event if a peripheral claim about school closures is corrected.
Making that distinction explicit lets event status be derived mechanically instead of editorially.

The README shows `"source_ids": ["src_01", "src_02"]` on the claim. That field does not exist. It
was replaced by `evidence[]`, which can express disagreement.

> **Sensitive domains are not a stored field.** The confirmation ruleset raises the bar for
> `conflict`, `elections`, `mass_casualty`, and `criminal_allegation`
> ([METHODOLOGY.md §4.1](METHODOLOGY.md#41-sensitive-domain-overrides)), but schema 0.1.0 has no
> field carrying that classification. It is determined in the policy layer from topics and claim
> type. Making it inspectable in the record is a v0.2 candidate.

---

## 7. Evidence edges and contradictions

Evidence is a **single directed edge list**, held on the claim.

```json
"evidence": [
  {
    "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2N1R",
    "stance": "supports",
    "quote": "Licences will be required for five-axis machining centres.",
    "span_hash": "sha256-16:4c1d9a0b7e35f882"
  },
  {
    "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2N3T",
    "stance": "contradicts",
    "span_hash": "sha256-16:b70e2f14aa9c5d63"
  }
]
```

| Field | Req. | Meaning |
|---|---|---|
| `source_id` | yes | A document in this event's `sources[]`. Dangling references fail validation. |
| `stance` | yes | `supports` or `contradicts`. |
| `quote` | no | Bounded verbatim excerpt. Capped at 300 characters, and further capped by the source's own `quotation_limit` — whichever is lower wins. Omitted where licensing forbids quotation. |
| `span_hash` | no | Locates the supporting span in the source document without reproducing it. |

Three properties matter.

**One edge list, not two.** The README's sketch also puts a `supports: [clm_…]` array on each
source. Two representations of one relationship drift the moment either side is written
independently. Embedded source documents carry no reciprocal array
([ADR-0010](../governance/decisions/ADR-0010-single-directed-evidence-edge-list.md)).

**Contradictions have a home.** The README promises "explicit contradiction and dispute records",
but a `source_ids` array cannot express disagreement — membership means support and there is no way
to say otherwise. `stance: "contradicts"` is that expression. The rule that turns contradiction
into `disputed` is in [METHODOLOGY.md §7](METHODOLOGY.md#7-contradiction-and-dispute).

**Spans are verifiable, not republishable.** `span_hash` is a truncated SHA-256 of normalized span
text: enough to confirm a span you already hold, not enough to reconstruct one you do not. This is
the general shape of the boundary in
[ADR-0013](../governance/decisions/ADR-0013-fingerprints-public-text-private.md) — fingerprints are
public, source text is not.

---

## 8. Publisher vs SourceDocument

These are different entities, and conflating them is the most common modelling error in news
systems. *Valdenia Public Broadcasting* is a publisher. *A specific article it ran at 15:04 on
19 July* is a source document. Reliability, ownership, and independence are properties of the
publisher and change on the timescale of years. URL, publication time, author, and classification
are properties of the document and are fixed at capture.
([ADR-0009](../governance/decisions/ADR-0009-publisher-vs-source-document.md).)

There are three representations, at decreasing levels of detail.

### 8.1 EmbeddedSource — inside the event

The per-event evidence view. Twelve required fields, chosen so an event file is readable on its own
in a diff.

```json
{
  "id": "src_01K0A2Z6RMTH7N4J9W8G5A2N1R",
  "publisher_id": "pub_01K0A2Z6RMTH7N4J9W8G5A2P1V",
  "publisher_name": "Meridian Wire Service",
  "reliability_tier": "A",
  "url": "https://mws.example/2026/07/19/meridia-export-licensing",
  "title": "Meridia publishes revised export licensing schedule",
  "published_at": "2026-07-19T15:04:00Z",
  "retrieved_at": "2026-07-19T15:19:00Z",
  "source_type": "official_primary",
  "independence_group": "meridian-wire-service",
  "language": "en",
  "content_hash": "sha256:9f2b…"
}
```

`publisher_name` and `reliability_tier` are **denormalized** from the registry. Denormalization is
accepted here for exactly one reason: the event file is the unit a human opens in a diff, and
resolving a publisher ID by hand to learn whether a source is tier A or tier D defeats that. They
are regenerated from the registry on every build, never edited in place.

Optional: `author`.

The embedded view carries no `supports[]` array, no licensing metadata, and no fetch diagnostics.

### 8.2 SourceDocument — the full record

The complete document record, with everything the pipeline needs and the event view does not
carry: `canonical_url`, `fetched_url`, `normalized_text_hash`, `license`, `quotation_limit`,
`redistribution`, `robots_state`, `paywalled`, `parse_status`, and `connector_version`.

Three of these decide what may be published:

| Field | Effect |
|---|---|
| `quotation_limit` | Maximum characters of this document permitted in an evidence `quote`. `0` means no quotation at all. |
| `redistribution` | `none`, `metadata_only`, `quote_limited`, or `full_text`. What the licence permits. |
| `robots_state` | `allowed`, `disallowed`, `unknown`. Whether retrieval was permitted. |

`normalized_text_hash` is the near-duplicate fingerprint — a hash of the text after NFKC folding,
casefolding, and punctuation stripping, so two syndicated copies differing only in typographic
quotes or a trailing byline collapse to the same value. It is publishable precisely because it is a
fingerprint and not text.

### 8.3 Publisher — in the registry

Publisher records live in `sources/registry.json`, not in event files, because a tier revision must
not rewrite every event that publisher ever touched. Required: `id`, `name`, `homepage`, `country`,
`access_method`, `reliability_tier`, `independence_group`, `ownership_group`,
`last_policy_review`. Optional: `robots_policy`, `terms_url`, `license`.

Full field semantics and the tier criteria are in [SOURCES.md](SOURCES.md).

---

## 9. Update manifest

One manifest per publication batch, stored beside the commit at
`updates/YYYY/MM/DD/HHMM.jsonl`. It is the authoritative record of what changed, and it is what
makes `change_type` a property of a transition rather than of an object.

This is the object the entire product rests on: an agent that pulls only the latest diff reads this
file and must be able to reconstruct exactly what moved.

```json
{
  "schema_version": "0.1.0",
  "data_status": "fixture",
  "id": "upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W",
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2R1X",
  "published_at": "2026-07-19T19:00:00Z",
  "base_commit": "3f9c1e7a…",
  "commit": "8d6a3b2c…",

  "added":         ["evt_01K0A2Z6RMTH7N4J9W8G5A2M1P"],
  "modified":      [],
  "confirmed":     [],
  "corrected":     [],
  "superseded":    [],
  "merged":        [],
  "split":         [],
  "retracted":     [],
  "rank_changed":  [],
  "metadata_only": [],
  "removed":       [],

  "counts": {
    "added": 1, "modified": 0, "confirmed": 0, "corrected": 0, "superseded": 0,
    "merged": 0, "split": 0, "retracted": 0, "rank_changed": 0,
    "metadata_only": 0, "removed": 0
  }
}
```

**Eleven arrays, all required, emitted even when empty.** Ten are change types; `removed` is a
window transition. An omitted empty array would make the manifest's shape depend on its content, so
a change type occurring for the first time would appear in the diff as an inserted line rather than
a populated one, and a consumer indexing by key would have to distinguish "nothing happened" from
"this field does not exist".

`counts` is redundant with the arrays by construction and carried anyway: a consumer deciding
whether a batch is worth fetching in full reads `counts` alone. The publication gate asserts
`counts[k] == len(arrays[k])` for every key. There is deliberately no `total` — it is derivable,
and a stored derived total is one more thing that can disagree with its inputs.

`base_commit` and `commit` bracket the change, so a consumer can `git diff` exactly this batch
without guessing at parentage.

### 9.1 Change types

| Type | Symbol | Meaning |
|---|---|---|
| `added` | `+` | A newly identified event entered the public feed. |
| `modified` | `~` | Material information changed. |
| `confirmed` | `~` | Previously developing information met the confirmation threshold. |
| `corrected` | `!` | A factual field or claim was corrected. A correction record is also emitted. |
| `superseded` | `~` | A newer event replaced this one. |
| `merged` | `~` | Duplicate event clusters were consolidated. |
| `split` | `~` | One event was separated into multiple distinct events. |
| `retracted` | `!` | The event was withdrawn. Terminal. |
| `rank_changed` | `~` | Stored `importance` moved by ≥ 0.01. |
| `metadata_only` | *(none)* | Non-substantive metadata changed. |
| `removed` | `-` | Left the active window. **Not a change type.** The event file and its history are untouched; only `latest.*` stops listing it. |

The commit subject projects these onto four symbols:

```text
news: 2026-07-19T19:00Z +2 ~2 !2 -1
```

`metadata_only` contributes to **no** symbol. Putting it in the subject line would imply material
change where there is none, and the subject is what a human scans
([ADR-0007](../governance/decisions/ADR-0007-change-type-in-manifest.md)).

---

## 10. Entities and locations

Two fields, one rule: **`locations[]` holds codes, `entities[]` holds names.**

```json
"locations": ["XB", "XB-KR"],
"entities": [
  { "id": "org_meridian_ministry_of_trade", "name": "Meridian Ministry of Trade", "type": "organization" }
]
```

`locations[]` accepts ISO 3166-1 alpha-2 and ISO 3166-2 subdivision codes, matching
`^[A-Z]{2}(-[A-Z0-9]{1,3})?$`. Display names in a machine-readable geography field cannot be
filtered on reliably, are language-dependent, and are politically contested in exactly the cases
where precision matters most. The README contradicts itself here — `["US"]` in one block and
`["United States"]` in another. Codes win
([ADR-0004](../governance/decisions/ADR-0004-locations-iso-codes-only.md)).

`Entity` is `{id, name, type}`, all required. `type` is one of `country`, `organization`, `person`,
`place`, `product`, `other`. Entity `id` is a stable slug, not a ULID — entity resolution is a
later concern, and minting permanent identifiers for entities the system cannot yet resolve would
create identifiers it would later have to break.

> Fixture data uses ISO 3166-1 **user-assigned** codes so it can never collide with a real country:
> `XA` (Valdenia), `XB` (Meridia), `XC` (Kestrel Islands).

---

## 11. Provenance

Every event carries a provenance block. Retrofitting provenance onto a published corpus is
impossible; designing it in costs nothing
([ADR-0012](../governance/decisions/ADR-0012-provenance-on-every-event.md)).

```json
"provenance": {
  "code_version": "0.1.0",
  "schema_version": "0.1.0",
  "ruleset_version": "confirmation-v1",
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2R1X",
  "model": null,
  "prompt_version": null
}
```

| Field | Req. | Meaning |
|---|---|---|
| `code_version` | yes | Platform version that wrote the record. |
| `schema_version` | yes | Contract the record was written against. |
| `ruleset_version` | yes | Confirmation ruleset in force. `"confirmation-v1"` today. |
| `build_id` | yes | `bld_` ULID of the build. Joins to the manifest. |
| `model` | no | Model identifier, if a model contributed. |
| `prompt_version` | no | Prompt template version, if a model contributed. |

`model` and `prompt_version` being absent means no model contributed. Any record a model touched
carries both, which makes the blast radius of a discovered model weakness queryable rather than
guessed at.

---

## 12. Enumerations

Every enum in the public contract, with the meaning of every value. All are defined in
[`common.defs.json`](../schema/common.defs.json) unless noted.

### 12.1 Event status

Seven states. The README's table lists six — it omits `dismissed`.

| Value | Meaning |
|---|---|
| `signal` | A potentially newsworthy development has been detected. Weak evidence, possibly a single document. |
| `developing` | Multiple signals exist, but material facts remain unsettled. |
| `confirmed` | Core claims meet the published verification threshold. |
| `disputed` | Reliable sources materially disagree about a core claim. |
| `resolved` | The active development reached a stable conclusion. |
| `retracted` | The record is no longer supported and is withdrawn. **Terminal.** |
| `dismissed` | The signal did not describe a real development. **Terminal.** |

`retracted` and `dismissed` differ in what they assert. `dismissed` says the system was wrong to
open the event. `retracted` says the event was real to open and its content is now withdrawn.
Legal transitions are in [METHODOLOGY.md §3](METHODOLOGY.md#3-status-transitions).

### 12.2 Claim status

| Value | Meaning |
|---|---|
| `proposed` | Extracted but not carried by the evidence: either not yet evaluated, or evaluated and left with fewer than two supporting sources and no rule satisfied. |
| `corroborated` | Supporting evidence exists from more than one source, but no confirmation rule is satisfied. |
| `verified` | Satisfies at least one rule of confirmation ruleset v1. |
| `disputed` | Supporting **and** contradicting evidence each independently satisfy a rule. Neither side can be dismissed, so the conflict is published rather than resolved. |
| `refuted` | Contradicting evidence satisfies a confirmation rule and supporting evidence does not. |
| `retracted` | Withdrawn by its sources, or removed on correction. |

`proposed` and `corroborated` are deliberately distinct: "not carried by the evidence" and "several
sources say it but none of them count" are different states, and collapsing them would hide which
claims the ruleset has actually seen.

`proposed` covers two situations that look different but publish identically — a claim not yet
evaluated, and a claim evaluated to nothing. That is intentional. Both mean the same thing to a
consumer: **the ledger is not asserting this.** Splitting them would invite readers to treat an
evaluated-and-unsupported claim as carrying more weight than an unevaluated one, when it carries
none. Which case applies is recoverable from `last_evaluated` and the evidence edges.

### 12.3 Claim type

| Value | Asserts |
|---|---|
| `occurrence` | That something happened |
| `quantity` | A number — casualties, volumes, magnitudes, amounts |
| `date` | When something happened or takes effect |
| `location` | Where something happened |
| `attribution` | Who said or did something |
| `causation` | That one thing caused another |
| `policy_change` | That a binding rule changed |
| `legal_status` | A legal or regulatory state |
| `financial_result` | A reported financial outcome |
| `organizational_action` | That an organization took an action |

Typing claims is what lets a correction be matched to what it actually corrected: a `quantity`
correction filed against an `occurrence` claim is a modelling error worth catching.

### 12.4 Source type

A property of the document, not of its publisher.

| Value | Meaning |
|---|---|
| `official_primary` | Issued by the institution the news is about — a regulation text, an agency bulletin, an official transcript. |
| `direct_evidence` | Non-narrative primary material — sensor readings, imagery, filings, datasets. |
| `primary_reporting` | Original reporting based on the publisher's own sourcing. |
| `expert_analysis` | Domain-expert interpretation of facts reported elsewhere. |
| `secondary_reporting` | Reporting derived from other outlets' work. |
| `aggregation` | Republished or collected content with no original reporting. |
| `press_release` | Promotional or announcement material issued by an interested party. |
| `social_attributable` | A social post attributable to an identified account, where attribution is verifiable. |

Only `official_primary` and `direct_evidence` carry special weight in confirmation ruleset v1
(rules R1 and R3).

### 12.5 Publisher reliability tier

| Tier | Meaning |
|---|---|
| `A` | Institutional-grade accuracy record, published corrections policy, verifiable editorial accountability. |
| `B` | Established outlet with a sound record; corrections handled but less formally. |
| `C` | Usable with corroboration. Never sufficient alone for any confirmation rule. |
| `D` | Aggregators and low-accountability sources. Signal only; never counts toward confirmation. |

Criteria and review schedule are in [SOURCES.md §4](SOURCES.md#4-reliability-tiers).

### 12.6 Topic

A closed vocabulary of eight:

`technology` · `science` · `business` · `politics` · `world` · `security` · `health` · `climate`

Closed rather than free-form because topics select ranking profiles and route subscriptions. A tag
nobody can subscribe to is a tag that hides an event.

### 12.7 Ranking profile

The eight topics plus `global`. Each has a published weight table in
[RANKING.md](RANKING.md) and a file in `rankings/`.

### 12.8 Change type

Ten values, listed with meanings and commit symbols in [§9.1](#91-change-types). `removed` is
manifest-only and is not a change type.

### 12.9 Evidence stance

`supports` · `contradicts`. Nothing else. "Mentions" is not a stance — a document that neither
supports nor contradicts a claim is not evidence for it.

### 12.10 Entity type

`country` · `organization` · `person` · `place` · `product` · `other`

### 12.11 Correction type

`factual` · `attribution` · `quantity` · `date` · `scope` · `retraction`

`retraction` is included here because withdrawing a statement is a correction of the strongest
kind, and routing it through the same record keeps every withdrawal in one auditable stream.

### 12.12 Data status

| Value | Meaning |
|---|---|
| `live` | Produced from real ingested sources. |
| `fixture` | Synthetic data describing invented entities. Not news. |

Every published record carries this field, and every generated Markdown file opens with a banner
when the value is `fixture`.

### 12.13 Source-document enums

Defined in [`source.schema.json`](../schema/source.schema.json):

| Enum | Values |
|---|---|
| `robots_state` | `allowed` · `disallowed` · `unknown` |
| `redistribution` | `none` · `metadata_only` · `quote_limited` · `full_text` |
| `parse_status` | `ok` · `partial` · `failed` |

### 12.14 Access method

Defined in [`source-registry.schema.json`](../schema/source-registry.schema.json):

`rss` · `atom` · `json_feed` · `api` · `sitemap` · `html`

---

## 13. Derived fields

Derived fields are computed on every build and must never be authored by hand. A hand-authored
derived field is a value that silently stops matching its own definition.

**`independent_source_count`**

```text
| { s.independence_group : s ∈ sources, ∃ claim c with (s, "supports") ∈ c.evidence } |
```

The count of distinct independence groups among documents that support at least one claim.
Documents that only contradict do not raise it; documents that support nothing do not raise it.
Ten syndicated copies of one wire report yield 1.

**`confidence`** (event)

```text
confidence = round(0.7 · mean(core claim confidences) + 0.3 · min(core claim confidences), 3)
           = 0.0  if there are no core claims
```

Weighting the minimum at 0.3 keeps one weak core claim visible instead of averaged away by four
strong ones.

**`importance`** — see [RANKING.md](RANKING.md).

**`duplication_ratio`** — in `ranking_hints`. Fraction of `sources[]` that are near-duplicates of
another document in the same set, by `normalized_text_hash` comparison.

**`status`** (event) — derived from the statuses of `core: true` claims. See
[METHODOLOGY.md §5](METHODOLOGY.md#5-from-claims-to-event-status).

---

## 14. Rankings

`rankings/<profile>.json` — regenerated wholesale on every build. This is where everything
time-dependent lives.

```json
{
  "schema_version": "0.1.0",
  "data_status": "fixture",
  "profile": "global",
  "generated_at": "2026-07-19T19:00:00Z",
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2R1X",
  "weights": { "affected_population": 0.13, "economic_consequence": 0.12, "…": 0 },
  "entries": [
    {
      "rank": 1,
      "event_id": "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P",
      "headline": "Meridia revises export licensing for precision machining equipment",
      "importance": 0.6,
      "confidence": 0.91,
      "freshness": 0.935,
      "rank_score": 0.584,
      "components": { "institutional_consequence": 0.109, "confidence_penalty": -0.009, "…": 0 },
      "path": "events/2026/07/19/15/evt_01K0A2Z6RMTH7N4J9W8G5A2M1P.json"
    }
  ]
}
```

`weights` publishes the profile's full eleven-feature table **inside the artifact**, so a ranking
file is self-explaining: the score, its inputs, and the weights that combined them all travel
together. `components` carries thirteen required keys — eleven weighted feature contributions plus
`confidence_penalty` and `duplication_penalty` as negative values — so the breakdown sums to the
published importance and a consumer can verify the arithmetic instead of trusting it.

`freshness` and `rank_score` appear **only** here. Ranking files churn on every build by design;
that churn is contained in nine files instead of being spread across every event record.

---

## 15. Corrections

Corrections are first-class data, appended to `corrections/YYYY-MM.jsonl`, one record per line.
The event file always shows current state; Git history preserves every prior state; the correction
record makes the change findable without walking history.

```json
{
  "schema_version": "0.1.0",
  "data_status": "fixture",
  "id": "cor_01K0A2Z6RMTH7N4J9W8G5A2S1Y",
  "event_id": "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P",
  "claim_id": "clm_01K0A2Z6RMTH7N4J9W8G5A2M2Q",
  "correction_type": "quantity",
  "previous_value": "Export licences are now required for four-axis machining centres.",
  "corrected_value": "Export licences are now required for five-axis machining centres.",
  "reason": "The published schedule specifies five-axis equipment.",
  "evidence_urls": ["https://mws.example/2026/07/19/meridia-export-licensing"],
  "published_at": "2026-07-19T18:00:00Z"
}
```

`claim_id` is optional — a correction can target an event-level field. **`evidence_urls` requires
at least one entry.** Corrections require evidence; an unevidenced correction would let the ledger
be rewritten by assertion, which is precisely what the version history exists to prevent.

The correction-versus-retraction distinction is in
[METHODOLOGY.md §8](METHODOLOGY.md#8-corrections-retractions-and-supersession).

---

## 16. The `latest` projections

### 16.1 `latest.json`

```json
{
  "schema_version": "0.1.0",
  "data_status": "fixture",
  "generated_at": "2026-07-19T19:00:00Z",
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2R1X",
  "window": {
    "recent_hours": 72,
    "extended_days": 14,
    "extended_statuses": ["developing", "disputed"],
    "from": "2026-07-05T19:00:00Z",
    "to": "2026-07-19T19:00:00Z"
  },
  "counts": { "by_status": { "…": 0 }, "by_topic": { "…": 0 } },
  "events": [ /* EventSummary[] */ ]
}
```

`window` publishes the membership rule alongside its result, so a consumer can tell an empty feed
from a narrow window. Thresholds are values rather than constants because self-hosted deployments
legitimately run different windows.

`counts` breaks the window down by status and by topic, with every key present even at zero — same
reason the manifest carries all its arrays.

### 16.2 EventSummary

Exactly **fourteen** fields, all required, no others.

| Field | |
|---|---|
| `id` | `version` |
| `headline` | `summary` |
| `status` | `first_seen` |
| `last_updated` | `importance` |
| `confidence` | `topics` |
| `locations` | `independent_source_count` |
| `last_change_type` | `path` |

The shape is fixed because `latest.jsonl` is a line-oriented stream: a consumer parsing one line at
a time cannot handle optional keys without branching on every field, and a shape that varies per
record defeats the format. `last_change_type` is required here although optional on the event —
every event in the feed got there through some transition, and a consumer filtering by change type
must not have to fetch the full record to find it.

What is absent is as deliberate as what is present. No `claims[]` or `sources[]`: those are the
bulk of an event and the reason to fetch its file. No `freshness`: it decays with wall-clock time
and lives in rankings. `path` is present so a consumer can go from summary to full record without
reconstructing a partition scheme.

### 16.3 `latest.jsonl`

One EventSummary per line, identical content and identical sort order to `latest.json`. Compact per
line — it is a stream format read a record at a time, where the readable-diff argument for
indentation does not apply.

### 16.4 `latest.md`

The human rendering of the same list, same order. Generated, never hand-edited. Opens with a
synthetic-data banner whenever `data_status` is `fixture`.

### 16.5 Active window

An event is in the active window when:

```text
last_updated within 72 hours of generated_at
  OR  status ∈ {developing, disputed}  AND  last_updated within 14 days of generated_at
```

Unsettled events get a longer window because dropping a disputed story out of the feed after three
days would quietly resolve it by omission — and a slow-moving disputed event is exactly the thing a
reader most needs to still be able to see. Leaving the window emits `removed` in the manifest; the
event file is not deleted or modified.

---

## 17. File layout and partitioning

```text
latest.md · latest.json · latest.jsonl
events/YYYY/MM/DD/HH/evt_<ULID>.json
updates/YYYY/MM/DD/HHMM.jsonl
rankings/{global,technology,science,business,politics,world,security,health,climate}.json
digests/hourly/  ·  digests/daily/
feeds/*.xml
sources/registry.json · sources/reliability.json · sources/ownership.json
corrections/YYYY-MM.jsonl
archives/index.json
schema/*.json
```

Event paths are validated against a pattern, not merely produced by convention:

```text
^events/[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]{2}/evt_[0-9A-HJKMNP-TV-Z]{26}\.json$
```

**Partitioned by `first_seen`, to the hour.** Not by `last_updated`, and not by the current date.
`first_seen` is immutable, so an event file is written once at one path and never moves. A moved
file appears in a diff as a delete plus an add — indistinguishable from a retraction followed by a
new event — which would corrupt exactly the signal the product exists to provide. The hour level
keeps directory sizes bounded at high publication rates.

> The README's layout sketch shows `events/2026/07/19/evt_*.json` without the hour level. The
> hour-partitioned form is authoritative.

---

## 18. Canonical JSON

Every published JSON artifact is serialized identically:

| Rule | Value |
|---|---|
| Key order | sorted, recursively |
| Indent | 2 spaces (`.json`); none (`.jsonl`) |
| Separators | `", "` / `": "` (`.json`); `","` / `":"` (`.jsonl`) |
| Unicode | `ensure_ascii=false` — characters, not escapes |
| Trailing newline | exactly one `\n` |
| Line endings | LF |
| NaN / Infinity | rejected |
| Encoding | UTF-8, no BOM |

Compact JSON would be smaller. The product is a Git diff a human can read, so one field per line
wins: a changed confidence score appears as a one-line diff instead of a rewritten blob.

---

## 19. Score quantization

Every score in the public record is a JSON number on `[0,1]` with **at most 3 decimal places**,
produced by `Decimal.quantize(ROUND_HALF_EVEN)`.

```text
0.9300000000000001   →   0.93
0.6187 − 0.009 − 0.010 = 0.5997   →   0.6
```

Half-to-even rather than half-up: half-up biases a long run of roundings upward, which across a
full feed would drift importance scores high. Trailing zeros are not preserved — `0.600` serializes
as `0.6`, because they are the same JSON number and emitting both forms would create exactly the
diff noise quantization exists to remove.

**The three-decimal constraint is a producer obligation, not a schema assertion.** It is
deliberately not expressed as `multipleOf: 0.001`: the reference validator implements `multipleOf`
on floats as an exact division test with no tolerance, which under IEEE-754 rejects 126 of the 1001
legal three-decimal values on `[0,1]` — including ordinary scores such as `0.94` and `0.47`. A
contract that rejects conforming data is worse than one that states the constraint and enforces it
at the producer, so `gitnews.core.canonical.score()` enforces it.

Ranking `components` values use a wider type: `[-1, 1]`, because penalties are contributions too
and are negative.

Consumers reproducing derived values should compute from the **published, quantized** inputs. The
publisher does the same, so `rank_score` recomputed from a ranking file's own `importance` and
`freshness` matches the file exactly.

---

## 20. Declared sort order for every published array

No array is ever emitted in insertion order. Every array below has a **total** order — no ties are
possible, so output cannot depend on input sequence.

| Artifact | Array | Sort key |
|---|---|---|
| `latest.json` | `events[]` | `rank_score` **desc**, `last_updated` **desc**, `id` **asc** |
| `latest.jsonl` | rows | identical to `latest.json` |
| `latest.md` | sections | identical to `latest.json` |
| `rankings/*.json` | `entries[]` | `rank_score` **desc**, `last_updated` **desc**, `event_id` **asc** |
| event | `claims[]` | `id` **asc** |
| event | `claims[].evidence[]` | `source_id` **asc**, then `stance` **asc** |
| event | `sources[]` | `id` **asc** |
| event | `topics[]` | lexical **asc** |
| event | `locations[]` | lexical **asc** |
| event | `entities[]` | `id` **asc** |
| event | `merged_from[]`, `split_into[]` | `id` **asc** |
| update manifest | all eleven change arrays | `id` **asc** |
| `corrections/*.jsonl` | rows | `published_at` **asc**, then `id` **asc** |
| `sources/registry.json` | `publishers[]` | `id` **asc** |
| `sources/ownership.json` | groups, members | `id` **asc** / lexical **asc** |
| `feeds/*.xml` | `<entry>` | identical to `latest.json` |
| explain-rank output | feature rows | weighted contribution **desc**, then feature name **asc** |

Object keys are not listed because canonical JSON sorts every key recursively
([§18](#18-canonical-json)). Ordering only needs declaring for arrays.

Two families of choice, each for a stated reason.

**Views sort by relevance.** `latest.*`, `rankings/*`, and the feeds are regenerated wholesale
every build. Reordering costs nothing there, and a feed ordered by anything other than rank would
be useless.

**Durable records sort by `id` ascending.** Because ULIDs are creation-ordered, `id` asc means
discovery order — and, more importantly, a claim whose confidence changes does not move within the
file. Sorting `claims[]` by `core` first, or by confidence, would read slightly better and would
make an unrelated field change reorder the array, producing a large diff for a small change. Diff
stability wins.

---

## 21. Schema versioning

`schema_version` appears on every published record. Version 0.1.0 is frozen.

| Change | Version impact |
|---|---|
| Adding an optional field | minor |
| Adding an enum value | minor |
| Removing a field | **major** |
| Making an optional field required | **major** |
| Removing an enum value | **major** |
| Changing a field's type or semantics | **major** |
| Changing a declared sort order | **major** — it changes published bytes |
| Changing a scoring formula | **major** if `ruleset_version` semantics move with it |

Any schema change requires a public proposal and review period, per the governance section of the
[README](../README.md). Procedure is in [CONTRIBUTING.md](../CONTRIBUTING.md).

---

## 22. Deviations from the dev guide

Every deviation from the source design is recorded as an ADR stating the tradeoff, rather than
being applied silently.

| ADR | Deviation | Why |
|---|---|---|
| [ADR-0006](../governance/decisions/ADR-0006-freshness-removed-from-event.md) | `freshness` removed from the event; published in `rankings/*.json` | Freshness decays with wall-clock time. On the event it makes builds non-deterministic, or forces a rewrite of every event on every batch — so every event appears `modified` in every diff, destroying the diff as a signal. |
| [ADR-0007](../governance/decisions/ADR-0007-change-type-in-manifest.md) | `change_type` moved to the update manifest; `last_change_type` cached on the event | `change_type` describes a transition, not a durable object. `"change_type": "added"` is meaningless on version 7. |
| [ADR-0008](../governance/decisions/ADR-0008-retracted-boolean-removed.md) | `retracted: bool` removed | Retraction had three representations — a status value, a change type, and a boolean. Three representations of one fact drift. `status: "retracted"` is authoritative. |
| [ADR-0004](../governance/decisions/ADR-0004-locations-iso-codes-only.md) | `locations[]` restricted to ISO codes | Display names in a filterable field are language-dependent and contested. Names live in `entities[]`. |
| [ADR-0009](../governance/decisions/ADR-0009-publisher-vs-source-document.md) | Publisher split from SourceDocument | Reliability changes on the timescale of years; a document's URL never changes. Merging them makes a tier revision rewrite history. |
| [ADR-0010](../governance/decisions/ADR-0010-single-directed-evidence-edge-list.md) | Evidence is one directed edge list on claims | The reciprocal `sources[].supports[]` array duplicated the relationship and drifted, and neither form could express contradiction. |
| [ADR-0012](../governance/decisions/ADR-0012-provenance-on-every-event.md) | `provenance` required on every event from v1 | Retrofitting provenance onto a published corpus is not possible. |
| [ADR-0003](../governance/decisions/ADR-0003-prefixed-ulid-identity.md) | Prefixed ULIDs, not slug-derived IDs | Identity must survive a headline rewrite. |
| [ADR-0013](../governance/decisions/ADR-0013-fingerprints-public-text-private.md) | Fingerprints public, source text private | Near-duplicate detection needs text the repository may not republish. |
| [ADR-0005](../governance/decisions/ADR-0005-byte-identical-determinism.md) | Determinism rules as a hard constraint | Byte-identical rebuilds are the Phase 1 exit gate. |
| [ADR-0014](../governance/decisions/ADR-0014-history-never-rewritten.md) | History is never rewritten | Corrections are commits, not amendments. |

The full set is in [`governance/decisions/`](../governance/decisions/).

---

## 23. Glossary

**Active window** — the set of events present in `latest.*`. Defined in [§16.5](#165-active-window).

**Build** — one execution of the publisher, identified by a `bld_` ULID, producing at most one commit.

**Build time** — the timestamp a build publishes as. An **input**, never read from the clock.

**Canonical JSON** — the byte-level serialization rules in [§18](#18-canonical-json).

**Change type** — one of ten classifications of a published transition. [§9.1](#91-change-types).

**Claim** — one discrete, checkable factual assertion within an event. [§6](#6-claims).

**Claim type** — what kind of assertion a claim makes. [§12.3](#123-claim-type).

**Confidence** — belief that an assertion holds, `[0,1]`. Distinct from importance.

**Core claim** — a claim on which the event's status depends. Only core claims drive event status.

**Correction** — a repair to a record that remains standing. [§15](#15-corrections).

**Data status** — `live` or `fixture`. [§12.12](#1212-data-status).

**Duplication ratio** — fraction of an event's sources that are near-duplicates of one another.

**Entity** — a named participant in an event, carrying a display name. [§10](#10-entities-and-locations).

**Event** — the primary object: a real-world development. [§5](#5-the-event-object).

**Evidence edge** — a directed link from a claim to a source document, with a stance. [§7](#7-evidence-edges-and-contradictions).

**Fingerprint** — a hash-derived representation of text used for near-duplicate detection. Public; the text is not.

**Freshness** — time decay factor, `2^(−age_hours/36)`. Ranking artifacts only. [RANKING.md](RANKING.md).

**Golden artifact** — a byte-exact stored copy of published output, asserted against in CI.

**Importance** — time-**independent** consequence score, `[0,1]`, stored on the event. [RANKING.md](RANKING.md).

**Independence group** — a slug identifying sources that do not corroborate each other. [SOURCES.md](SOURCES.md).

**Independent source count** — distinct independence groups supporting at least one claim. [§13](#13-derived-fields).

**Manifest** — the per-batch record of everything that changed. [§9](#9-update-manifest).

**Provenance** — how a record was produced: code, schema, ruleset, build, model. [§11](#11-provenance).

**Publisher** — an organization that publishes source documents. A registry entity. [§8.3](#83-publisher--in-the-registry).

**Quotation limit** — the maximum characters of a document permitted in an evidence quote.

**Rank score** — `importance · (0.6 + 0.4 · freshness)`. Ranking artifacts only.

**Ranking hints** — the cached feature vector an event was scored on. [§5.3](#53-ranking-hints).

**Ranking profile** — a published weighting of the eleven features. [§12.7](#127-ranking-profile).

**Reliability tier** — `A`–`D` publisher grade. [§12.5](#125-publisher-reliability-tier).

**Removed** — a window transition, not a change type: an event left the active feed.

**Retraction** — withdrawal of a record no longer supported. Terminal.

**Ruleset version** — the identifier of the confirmation rules in force. `confirmation-v1`.

**Schema version** — the public contract version a record validates against. `0.1.0`.

**Sensitive domain** — a category that raises the confirmation bar. Policy-layer, not a stored field. [METHODOLOGY.md §4.1](METHODOLOGY.md#41-sensitive-domain-overrides).

**Signal** — the weakest event status: something may have happened.

**Slug** — a non-identifying, mutable human label. Never a key.

**Source document** — one retrieved document offered as evidence. [§8](#8-publisher-vs-sourcedocument).

**Span hash** — a truncated digest locating an evidence span without reproducing it.

**Stance** — `supports` or `contradicts`. [§12.9](#129-evidence-stance).

**Status** — the event lifecycle state. [§12.1](#121-event-status).

**Supersession** — replacement of one event object by a newer one, both records preserved.

**Syndication** — republication of one outlet's report by others. Detected, and collapsed to one independence group.

**Topic** — one of eight controlled tags. [§12.6](#126-topic).

**Update** — a published batch of changes, identified by a `upd_` ULID.

**Version** — an event's revision counter, incremented on material changes only.

---

## See also

- [METHODOLOGY.md](METHODOLOGY.md) — lifecycle, confirmation rules, corrections, model boundaries
- [RANKING.md](RANKING.md) — features, weights, penalties, freshness
- [SOURCES.md](SOURCES.md) — registry fields, tiers, independence, licensing
- [CONTRIBUTING.md](../CONTRIBUTING.md) — schema change procedure
- [STATUS.md](../STATUS.md) — what is actually running
