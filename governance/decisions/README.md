# Architecture Decision Records

Guide §34.10: *"Write an architecture decision record for every irreversible decision."*

Each record states the forces at the time of the decision, what was decided, what it costs, and what
would make it worth reopening. They are **not** rewritten to match what happened later — a decision
that turns out wrong gets a new ADR that supersedes it, so the reasoning trail stays intact. That is
the same discipline the ledger itself applies to news (Principle 2, *history over overwrite*).

All sixteen are **Accepted**, dated 2026-07-20. ADR-0015 was decided by the repository owner; the
rest by the development agent (orchestrator). ADR-0016 amends ADR-0009 — superseding records are
added rather than editing the original, per the discipline above.
The frozen contract they implement is `../BUILD_PLAN.md` §2.

## Index

| ADR | Decision | One-line summary |
|---|---|---|
| [0001](ADR-0001-platform-subtree.md) | Platform as `platform/` subtree, not a separate repository | Guide §7 mandates split repos, but creating one is an owner-reserved outward-facing act; a self-contained subtree preserves the extraction boundary with zero import rewrites. |
| [0002](ADR-0002-python-312-minimal-dependencies.md) | Python 3.12, minimal dependencies, no Pydantic | JSON Schema is already the public contract; a second model layer means two sources of truth where the more permissive one silently ships records consumers reject. |
| [0003](ADR-0003-prefixed-ulid-identity.md) | Prefixed ULID identity, never headline-derived slugs | Headlines change and `first_seen` moves on merge, so the README's `evt_20260719_us_semiconductor_export_rules` would either lie or break every stored reference. |
| [0004](ADR-0004-locations-iso-codes-only.md) | `locations[]` is ISO 3166 codes only; names live in `entities[]` | The README contradicts itself (`["US"]` vs `["United States"]`); names are unfilterable, language-locked, and unvalidatable, and a rename would rewrite history. |
| [0005](ADR-0005-byte-identical-determinism.md) | Byte-identical determinism as a tested invariant | Canonical JSON, declared total sort orders, quantized scores, and `build_time`/entropy as inputs — because a diff is only signal if only real changes appear in it. |
| [0006](ADR-0006-freshness-removed-from-event.md) | `freshness` removed from the event, published in `rankings/` | **Formal deviation from guide §8.3.** Stored freshness either breaks determinism or rewrites every event every five minutes, destroying the diff — which is the product. Time-independent `importance` stays on the record; time-dependent `freshness`/`rank_score` live in the view. |
| [0007](ADR-0007-change-type-in-manifest.md) | `change_type` moves to the update manifest; one enum, two projections | A transition label is meaningless on version 7 of a state; the manifest is authoritative, the event caches `last_change_type`, and the commit symbols `+ ~ ! -` become a computed projection with `metadata_only` mapping to no symbol. |
| [0008](ADR-0008-retracted-boolean-removed.md) | `retracted` boolean removed; `status` is authoritative | Three representations of one fact drift, and the failure mode is showing withdrawn news as live — the worst output this system can produce. |
| [0009](ADR-0009-publisher-vs-source-document.md) ⚠️ *amended by [0016](ADR-0016-registry-reconciliation-and-document-level-independence.md)* | Publisher (registry entity) and SourceDocument (per-URL evidence) split | Copying `reliability_tier` and `independence_group` per document makes confirmation depend on which stale copy was read and lets one wire story count as three independent sources. |
| [0010](ADR-0010-single-directed-evidence-edge-list.md) | One directed, stance-labelled evidence edge list on claims | Kills the guaranteed-drift bidirectional duplicate (`claims[].source_ids` + `sources[].supports`) and gives contradictions a home — the README promised contradiction records the object could not hold. |
| [0011](ADR-0011-no-synthetic-data-at-repo-root.md) | No synthetic event data at the repo root; publish to a temp repo | Four independent safety layers — invented entities, ISO user-assigned country codes, RFC 2606 reserved URLs, required `data_status: "fixture"` — because fabricated news from a provenance product is the worst possible failure. |
| [0012](ADR-0012-provenance-on-every-event.md) | Provenance block on every event from schema 0.1.0 | Retrofitting is infeasible: the conditions that produced a record exist only at production time, and backfilling a guess manufactures provenance inside a provenance system. |
| [0013](ADR-0013-fingerprints-public-text-private.md) | Fingerprints public, source text private | Independence detection needs near-duplicate text comparison (guide §10.1) that the content policy forbids republishing (§25.1); publish only values whose bit-width is far below the entropy of the text they summarize. |
| [0014](ADR-0014-history-never-rewritten.md) | History is never rewritten; archives are made by copy | Immutable history, `git pull` as the interface, and a bounded live repo cannot all hold; `--filter=blob:none --depth=1` keeps *consumer* cost flat, and the residual server-side growth is escalated to the owner. |
| [0015](ADR-0015-dual-license-apache-code-cc-by-nc-data.md) | Apache-2.0 for code and schemas, CC BY-NC 4.0 for published data | Owner-directed non-commercial licensing. `schema/` stays permissive because an NC interface definition would bar anyone from writing a commercial client for a public feed while protecting nothing. Three README statements were corrected in the same change. |
| [0016](ADR-0016-registry-reconciliation-and-document-level-independence.md) | Registry reconciliation; independence is a document-level fact | Amends ADR-0009. Independence belongs to the *document*, not the publisher — a syndicated copy is not independent of the wire story it reproduces. `publisher_name`/`reliability_tier` stay denormalized for self-containment but are reconciled against the registry at build time. |

## Formal deviations from the dev guide

Guide §34 requires deviations to be recorded rather than absorbed. Three:

- **ADR-0006** — `freshness` removed from the event object (guide §8.3 lists it there).
- **ADR-0007** — `change_type` moved from the event to the update manifest (guide §8.3).
- **ADR-0008** — the `retracted` boolean removed from the event object (guide §8.3).

All three concern the same sketch, and all three follow from the guide's own constraints —
§16.2 determinism and the five-minute publication cadence — being applied to the fields it lists.

## Open questions escalated to the owner

These are named inside the ADRs and are deliberately **not** resolved by this build (guide §34.15):

- creating the `git-news-platform` repository (ADR-0001) and the archive repositories (ADR-0014);
- live-repository growth strategy once size binds — rotate, mirror, or accept (ADR-0014);
- takedown demands that require actual erasure, which this build's invariants cannot satisfy
  (ADR-0014, ADR-0013);
- retention and legal exposure of the private source-text store (ADR-0013);
- per-record signing of the provenance block (ADR-0012);
- adding any **real** publisher to the source registry (ADR-0009, ADR-0011).

## Writing a new ADR

Copy the structure of any existing record:

```markdown
# ADR-NNNN: <title>

**Status:** Accepted
**Date:** YYYY-MM-DD
**Deciders:** <who>

## Context
## Decision
## Consequences
## Alternatives considered
## Revisit when
```

The value is in **Context** and **Alternatives considered**. A record that only states the decision
is worthless — the decision is already visible in the code. What is not recoverable later is the set
of options that were live at the time and the reason the others lost.

State costs honestly. Every decision here has one, and each ADR names it.
