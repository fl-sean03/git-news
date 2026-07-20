# ADR-0007: `change_type` belongs to the update manifest; one enum with two projections

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Two separate problems, with one resolution.

### Problem 1 — `change_type` is on the wrong object

The README's event model carries `"change_type": "modified"` on an object that also carries
`"version": 7`. Ask what that field asserts. Version 7 is a **state**. "modified" describes the
**edge** from version 6 to version 7 — one of six transitions the event has already traversed. Storing
the most recent edge label on the node has three failures:

- **It loses the other six.** Git preserves the previous *bytes*, but not the *classification* of
  each step. From a text diff you can see that a field changed; you cannot recover that the change
  was ruled a `correction` rather than a `modification`. That distinction is editorially
  load-bearing — corrections are a first-class product feature with their own record type — and it
  is not reconstructable after the fact.
- **Its meaning depends on when you read it.** The same event says `added` on Monday and `corrected`
  on Thursday, with no indication that the field is a moving pointer rather than a property.
- **It cannot distinguish now from ever.** A freshly created v1 event and an event that was created
  months ago and never touched both read `change_type: "added"`. For one that is a statement about
  this batch; for the other it is a statement about the distant past. Consumers filtering "show me
  what was added" cannot tell them apart.

### Problem 2 — three vocabularies for one concept

The README defines the same concept three times, and the definitions do not agree:

1. **The ten-value table** — `added, modified, confirmed, corrected, superseded, merged, split,
   retracted, rank_changed, metadata_only`.
2. **The four commit symbols** — `+ ~ ! -`, where `-` is documented as "removed from active feed",
   a value that **does not appear in the ten-value table at all**.
3. **The webhook payload** — `"events": {"added": 14, "modified": 9, "corrected": 1, "retracted": 1}`,
   a four-key object that silently drops six of the ten types.

Vocabulary 3 already contradicts the README's own subscription example on the same page, which
subscribes to `"change_types": ["added", "confirmed", "corrected", "retracted"]` — so a consumer
subscribes to `confirmed` and receives a payload with nowhere to report it. Three vocabularies for
one concept is three opportunities to disagree, and two of them are already disagreeing before a
single line of code exists.

## Decision

**One canonical enum. The manifest is authoritative. Everything else is a computed projection.**

- **The enum has ten values**, defined once in `common.defs.json` and `$ref`'d everywhere. It is the
  only change vocabulary any record uses.
- **`updates/YYYY/MM/DD/HHMM.jsonl` is authoritative.** Each entry carries the event id, the version
  transition, and the change type. The manifest carries all ten arrays **plus `removed`**.
- **`removed` is not a change type.** It is a **window transition**: the event left the active window
  because `last_updated` aged past 72 hours (or 14 days for `developing`/`disputed`). *Nothing about
  the event changed* — the view's membership changed. Modelling it as a change type would have the
  event's own record assert a change that never happened to it. It gets its own manifest array and
  its own symbol.
- **The commit-symbol projection is computed, never stored:**

  | Symbol | Covers |
  |---|---|
  | `+` | `added` |
  | `~` | `modified`, `confirmed`, `superseded`, `merged`, `split`, `rank_changed` |
  | `!` | `corrected`, `retracted` |
  | `-` | `removed` (window transition, not a change type) |

- **`metadata_only` maps to no symbol.** It is counted in the manifest and invisible in the commit
  subject. A subject line reading `~1` when nothing material changed teaches consumers to distrust
  the subject line, and once they distrust it they read every manifest, which defeats the purpose of
  having a summary at all. The subject summarizes *material* change; metadata is by definition not
  material; the manifest is one file away for anyone who needs completeness.
- **The event caches `last_change_type`** so `EventSummary` in `latest.json` can be filtered without
  joining a manifest. It is documented as derived, regenerated from the same pass that writes the
  manifest, and **if the two disagree the manifest wins**.

On that last point, since this build removes duplicated representations three times over
(ADR-0008, ADR-0009, ADR-0010): `last_change_type` is a *bounded* redundancy and the others were
not. It has exactly one writer, its derivation is one line in the same code path that emits the
manifest, and it is explicitly non-authoritative. The rejected duplicates each had multiple writers,
independent update paths, and no declared winner. The distinguishing test is whether disagreement is
*possible without a bug in a single function* — here it is not.

## Consequences

- **`!` conflates `corrected` and `retracted`.** These differ in kind: one repairs a fact, the other
  withdraws the record. The symbol loses that, and a consumer scanning commit subjects cannot tell a
  correction from a retraction. Accepted — four symbols is the format the README commits to, the
  subject is a headline not a report, and the manifest disambiguates immediately. A fifth symbol
  would be a public contract change.
- **`rank_changed` sits under `~`,** so a purely score-driven move looks like a content change in the
  subject. Mitigated twice: the ≥ 0.01 threshold keeps it from firing on noise, and ADR-0006 keeps
  clock decay out of `importance` entirely. Without ADR-0006 this symbol would fire on nearly every
  event on every build and `~` would become worthless.
- **The webhook payload must change.** Its four-key `events` object becomes the full enum plus
  `removed` (or a list of `{change_type, count}`). This is a README correction, recorded here so it
  is found now rather than diagnosed as a bug later.
- **Per-event change history now requires a scan.** Answering "how did this event change across forty
  versions?" means walking manifests or `git log` rather than reading one field. `gitnews event <id>
  --history` exists to make that a single command, but the underlying cost is real and is the price
  of not storing an unbounded array on the hot object.
- Consumers filtering on `change_types` get the full enum, including the six the webhook example
  dropped.

## Alternatives considered

- **Keep `change_type` on the event, drop the manifest.** Rejected: there is no place to record
  `removed` (which belongs to no single event's record), no way to describe a batch as a unit, and
  the guide §35.8 reconstruction proof needs one authoritative document per batch.
- **Keep both, both authoritative.** Rejected — precisely the two-sources-of-truth pattern this build
  removes elsewhere, with the added twist that the two would be written by different code paths.
- **Store the full change history on the event** (`changes: [{version, type, at}]`). Rejected: it
  grows without bound on the object rewritten most often, it duplicates every manifest, and git plus
  the manifest series already *is* the change log — addressed by time rather than by event. The cost
  is noted under Consequences rather than hidden.
- **Drop `metadata_only` and simply not publish metadata changes.** Rejected: metadata changes alter
  the bytes, so the diff shows them regardless. A change the tree contains and the manifest denies
  breaks reconstruction — the same failure mode as ADR-0006's Outcome A, reached differently.
- **Give `removed` a change-type value in the enum.** Rejected on the modelling ground above: it is a
  statement about the view, not about the event, and conflating them means an event record can claim
  a change that never occurred.
- **Emit one symbol per enum value (ten symbols).** Rejected: an unreadable subject line is the same
  as no subject line, and the README's four-symbol format is already a published contract.

## Revisit when

The commit subject needs a fifth symbol (splitting `corrected` from `retracted` is the most likely
candidate); or when webhook consumers demonstrate that `~` is too coarse for their filtering — noting
that the manifest already carries the fine-grained answer, so the fix would be in the payload
projection, not in the enum.
