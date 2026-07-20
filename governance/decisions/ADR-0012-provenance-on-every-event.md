# ADR-0012: Every event carries a provenance block from schema 0.1.0

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Guide §2.8 requires provenance. The README makes the claim that depends on it:

> Given the same source inputs, model versions, rules, and configuration, the resulting repository
> state can be reproduced.

That sentence is only checkable if each record states *which* model version, *which* rules, and
*which* configuration produced it. Without that, the claim is unfalsifiable — and for a product whose
entire proposition is auditability, an unfalsifiable audit claim is indistinguishable from a false
one.

**The decision that actually needs arguing is the timing, not the content.** Provenance is one of the
few fields that is genuinely **not retrofittable**. It describes the conditions under which a record
was produced, and those conditions exist only at production time. Add the field in 0.4.0 and every
record written before then has a permanent hole: you cannot determine which ruleset version scored an
event six months ago, because the only witness was a process that has long since exited. Git history
preserves the *code*, but not the binding of a specific record to a specific code version — and that
binding is the whole point. Backfilling a plausible guess is strictly worse than leaving the hole:
it manufactures provenance, inside a provenance system.

The need is concrete, not abstract. Confirmation thresholds are governance-reviewed and *will* change.
When ruleset v2 ships, the immediate question is "which events were confirmed under v1?" With
`ruleset_version` on the record that is a grep. Without it, it is unanswerable, and the only remedy is
re-deriving the entire corpus under v2 — which rewrites every event and destroys the diff, ADR-0006's
failure mode arriving through governance instead of through the clock. The same reasoning applies to a
model regression: `model` plus `prompt_version` scopes the blast radius to the affected records rather
than the whole ledger.

## Decision

Every event carries:

```json
"provenance": {
  "code_version":    "…",
  "schema_version":  "0.1.0",
  "ruleset_version": "…",
  "build_id":        "bld_…",
  "model":           "…",   // optional
  "prompt_version":  "…"    // optional
}
```

The block is **required**. `model` and `prompt_version` are optional *only* because a
deterministically derived record has no model — and their **absence is itself meaningful**: it asserts
that no model was involved in producing this record. That is why they are omitted rather than set to
`null`; a null would be ambiguous between "no model" and "not recorded," which is the exact ambiguity
this ADR exists to prevent.

`build_id` (a `bld_*` ULID) ties the record to one publication run, and through it to the manifest,
the commit, and — via ADR-0005 — a reproducible rebuild.

## Consequences

- **Every event grows by roughly six lines.** At scale that is real bytes, and it feeds the repository
  growth ADR-0014 escalates. It is the price of the audit claim, and it is named rather than hidden.
- **Provenance describes the last write, not the current code — state this explicitly or it will be
  misread.** A `code_version` bump does **not** trigger a sweep rewriting untouched events; provenance
  is updated only when the record is otherwise updated. So an event untouched for a week carries last
  week's `code_version`. That is correct, and it is what an auditor actually wants ("what produced
  *this* record?"), but a consumer expecting "the version currently deployed" will misinterpret it.
  `docs/DATA_MODEL.md` must say which one it is.
- **The alternative — sweeping provenance on every version bump — is unacceptable** for the reason in
  ADR-0006: it rewrites every event for a non-event, destroying the diff.
- **There is a determinism interaction worth stating, because it looks like a contradiction.**
  `build_id` is a ULID, and two builds minting different ULIDs would break byte-identical rebuild.
  The resolution is that `build_id` is derived from the pinned `build_time` and caller-supplied
  entropy — both **inputs** under ADR-0005 — so two builds with the same inputs produce the same
  `build_id`. This is precisely why entropy is a parameter rather than `os.urandom()`; the provenance
  requirement and the determinism requirement are only compatible because of that choice.
- Auditing "what changed when the ruleset changed" becomes a grep instead of an archaeology project.

## Alternatives considered

- **Provenance in a sidecar file keyed by event id.** Rejected: two files to keep synchronized (see
  ADR-0008, ADR-0010 for how that goes), and the sidecar is the first thing dropped by anyone copying
  an event JSON somewhere else.
- **Provenance only in the update manifest.** Rejected: manifests are per-batch, so finding an old
  event's provenance means scanning manifests backwards to its last touch. Worse, manifests are
  eventually archived (ADR-0014) while event files stay live — so the provenance would leave the live
  repository while the record it describes remained.
- **Provenance only on records a model touched.** Rejected: absence would then be ambiguous between
  "no model involved" and "field not populated for this record," which is the same ambiguity the
  omitted-versus-null decision above resolves — and at record granularity it is unrecoverable.
- **Defer to schema 1.0.** Rejected: the hole is permanent, per the Context.
- **A single opaque `provenance_hash` covering all inputs.** Rejected: it proves two records shared
  inputs but cannot answer "which ruleset version?", which is the actual operational question.

## Revisit when

Schema 1.0 — specifically to consider signing the provenance block. The README already mentions
"signed provenance attestations" for release snapshots; extending that to per-record signing is a
larger question (key management, rotation, what a signature would attest to) and an owner decision,
not an agent's.
