# ADR-0010: Evidence is one directed, stance-labelled edge list on the claim

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The README models the claim↔source relationship **twice, in opposite directions, inside the same
object**:

```json
"claims":  [ { "id": "clm_…", "source_ids": ["src_01", "src_02", "src_03"] } ],
"sources": [ { "id": "src_01", "supports": ["clm_…"] } ]
```

These are the same edges. Nothing keeps them consistent except discipline in the code that writes
them, and both halves validate independently — a claim asserting three sources while one of those
sources asserts it supports nothing is a perfectly valid document under any schema that can be
written for this shape.

This is not a "might drift" duplicate; it is a **will-drift** duplicate. Adding an edge requires two
coordinated writes. Removing one requires two coordinated deletes, and deletion is where this kind of
bug always lands, because the removal path is exercised less and reviewed less than the insert path.
The first time a source is dropped from a claim and the reciprocal array is not updated, the event
file contains two contradictory statements about its own evidence and reports no error.

**The second failure is worse, and it is a missing feature rather than a latent bug.** Both arrays are
*unlabelled*, so they can express exactly one relation: support. Meanwhile the README promises, as a
headline trust feature, "explicit contradiction and dispute records" — and the object has nowhere to
put one. A source that **contradicts** a claim can only be represented by leaving it out, which is
indistinguishable from a source that simply never addressed the claim. The single most valuable thing
a verification ledger can say — *"this reliable source says the opposite"* — is unrepresentable in the
model as drafted. The `disputed` status has no data behind it.

## Decision

One directed edge list, on the claim, labelled with a stance:

```json
"evidence": [
  {
    "source_id": "src_01K0A2Z6RMTH7N4J9W8G5A2M1P",
    "stance": "supports",
    "quote": "…",
    "span_hash": "sha256-16:…"
  }
]
```

- **`stance ∈ {supports, contradicts}`.** Two values, each with defined consequences in the
  confirmation ruleset and the independence count.
- **Sources carry no reciprocal array.** `sources[]` holds documents; it holds no claim references.
- **Reverse lookup is computed, not stored.** "Which claims does `src_07` touch?" is a scan of
  `claims[].evidence` within the one event — bounded by that event's own size, performed by the CLI.
  An index is a derived artifact; deriving it on read cannot go stale, whereas storing it can.
- **`quote` is optional** and bounded by quotation limits (guide §25.1). **`span_hash`** locates the
  evidence inside the source document without republishing it (ADR-0013), so a third party holding
  the source can verify the span while one who does not cannot reconstruct it.

**Why the edge lives on the claim rather than the source.** Verification is claim-local. Every rule in
the confirmation ruleset — "≥ 1 official primary source at tier A", "≥ 2 sources in distinct
independence groups" — is a question about *one claim's* edges. Attaching them to the claim makes each
rule a local computation over a single object with no cross-referencing. It also matches what is and
is not self-contained: a claim without its evidence is not meaningful, while a source without its
edges still is — it is a document.

`independent_source_count` derives from this one structure and nothing else:

```text
| { s.independence_group : s ∈ sources, ∃ claim c with (s, "supports") ∈ c.evidence } |
```

Note the consequence, which is correct and deliberate: **a source that only contradicts does not
raise the independent source count.** A count of independent *confirmation* must count confirmations.

## Consequences

- **Contradictions become representable, countable, and rankable.** `disputed` (in the status machine)
  acquires a mechanical definition — reliable sources on both stances of a core claim — instead of
  being an editorial judgement with no evidence behind it. This is the feature the README promised and
  the object could not deliver.
- **Reverse lookup costs a scan.** For an event with tens of sources and tens of claims this is
  microseconds. It is named here explicitly so that nobody later "optimizes" it by reintroducing the
  reciprocal array and with it the drift.
- **A source with no edges in any claim is legal**, and now means something specific: it is context,
  or it was clustered in and not yet mined for claims. Under the two-array model this state was
  indistinguishable from a synchronization bug. It should raise a validation *warning*, not an error.
- **The `!` and evidence layers stay decoupled from source ordering**, since evidence sorts by
  `source_id` and `sources[]` sorts independently — both totally ordered per ADR-0005.
- **Migration note for anyone reading the README first:** `claims[].source_ids` and
  `sources[].supports` do not exist. The former is recoverable as
  `[e.source_id for e in claim.evidence if e.stance == "supports"]`.

## Alternatives considered

- **Keep both arrays; generate one from the other at publish.** Rejected. The duplicate still ships,
  consumers still read both, and a skipped derivation is silent. Every consumer pays the cost of the
  duplicate forever to save one scan in one CLI command. (Contrast ADR-0007's `last_change_type`,
  which is an accepted derived field: it is scalar, explicitly non-authoritative, and gates nothing.)
- **Put the edges on the source** (`sources[].evidence: [{claim_id, stance}]`). Symmetric, equally
  non-duplicative, and a defensible design. Rejected because verification is claim-local (above), and
  because it makes the claim — the object that carries a truth status — dependent on scanning every
  source to know its own support.
- **A separate top-level `edges[]` array on the event.** Rejected: a third place to look for a
  relationship that belongs to a claim, and it makes claims non-self-contained for no gain at this
  scale. This is the right shape *if* evidence ever needs to cross event boundaries — a source
  supporting a claim in a different event — which is real but not 0.1.0.
- **A richer stance vocabulary** (`supports, contradicts, mentions, partially_supports, context`).
  Rejected for 0.1.0. Every additional stance needs a defined effect on the confirmation ruleset and
  on `independent_source_count`, and an enum value with undefined consequences invites inconsistent
  authoring that is invisible until someone audits it. Two stances with defined semantics beat five
  with vibes. `partially_supports` is the first candidate if annotation data shows the binary forces
  bad calls.
- **Store the stance implicitly by putting contradictions in a separate `contradictions[]` array.**
  Rejected: that is the same edge type in two arrays again, and it means every consumer must read
  both to know a claim's evidential state.

## Revisit when

Cross-event evidence becomes necessary (promoting edges to a top-level or cross-document structure);
or when annotation data demonstrates a measurable error rate forced by the two-value stance.
