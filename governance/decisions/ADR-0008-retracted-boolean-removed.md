# ADR-0008: The `retracted` boolean is removed; `status` is authoritative

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The README represents retraction **three times, in three ways, in one document**:

1. `status: "retracted"` — in the event-status table.
2. `change_type: "retracted"` — in the update-semantics table.
3. `"retracted": false` — a boolean field on the event object.

Three representations of one fact is not redundancy, it is a race. Enumerate the states the schema
permits and the problem is immediate:

- **`status: "retracted"` with `retracted: false`.** Both fields sit on the same object; neither is
  marked authoritative. Half of consumers will check one, half the other. Nothing in JSON Schema can
  constrain an enum against a sibling boolean without a conditional schema, so **both of these
  records validate**.
- **`status: "confirmed"` with `retracted: true`.** A confirmed retracted event. Meaningless, and
  representable.
- **A publisher bug that updates one and not the other is invisible in testing.** It is visible only
  to whichever half of consumers read the stale field — and the failure mode is *displaying retracted
  news as live*. That is the single worst output this system can produce. It is the one error that
  attacks the product's reason to exist.

There is also an expressiveness failure independent of the drift. The status machine has **two**
terminal not-live states: `retracted` (the record was published and is now withdrawn) and `dismissed`
(the signal never met the bar and was never published as real). These are editorially very different
— one is an admission of error, the other is routine filtering. A boolean flattens them, and the
flattening is user-visible: `retracted: false` on a dismissed event says "not retracted," which is
true and completely misleading.

## Decision

- **`status` is the single authoritative field.** `retracted` is not in the schema.
- **`status: "retracted"` is terminal.** The status machine permits no transition out of it.
- **`change_type: "retracted"` remains**, in the manifest (ADR-0007), describing the **transition
  into** that status.

That last distinction carries the whole design and is worth stating flatly:

> **`status` is where the event is. `change_type` is how it got there in *this batch*.**

An event retracted three days ago has `status: "retracted"` today, and today's manifest correctly says
nothing about it — because nothing happened to it today. One node label, one edge label, no boolean.

## Consequences

- **Consumers check `status != "retracted"` rather than `!retracted`.** Marginally more typing, and
  exactly one place to look. Documented in `docs/DATA_MODEL.md` and reflected in the README's query
  examples.
- **"Show me live events" is a five-value membership test** — `status ∈ {signal, developing,
  confirmed, disputed, resolved}` — rather than one negation. This is a real ergonomic cost. It is
  softened by the fact that `latest.json`'s active window already excludes retracted events by
  policy, so the common case needs no filter at all; the cost lands only on consumers walking raw
  event files.
- **A retracted event stays in its file and in history permanently.** Intended — "Corrections never
  silently overwrite history" — and `status` makes the withdrawal *loud* rather than implicit by
  absence. An event that vanished would be indistinguishable from one that was never there.
- **A future Postgres store loses the cheap `WHERE retracted = false` index shape.** Trivially
  recovered with an index on `status` or a partial index. Noted explicitly so that nobody
  "rediscovers" the boolean later as a performance optimization and reintroduces the drift.
- The schema gets simpler: one enum, one status machine that can actually enforce legality, no
  cross-field conditional validation.

## Alternatives considered

- **Keep the boolean, derive it from `status` at publish time.** Rejected, and this is the tempting
  one. A derived duplicate still ships in the bytes, is still read as authoritative by consumers who
  find it first, and is still wrong whenever the derivation is skipped or ordered wrongly. Compare
  ADR-0007's `last_change_type`, which *is* an accepted derived field: that one is explicitly
  non-authoritative, is not a gate on anything, and disagreement requires a bug in the single
  function that writes both. A boolean that consumers reasonably read as *the* liveness gate is not
  in that category — its failure mode is publishing withdrawn news.
- **Keep the boolean and drop `retracted` from the status enum.** Rejected: then `confirmed` +
  `retracted: true` and `disputed` + `retracted: true` are both representable and unconstrained, and
  the status machine loses its terminal state — meaning nothing prevents a retracted event from
  transitioning back to `confirmed`.
- **A separate `retraction: {at, reason, correction_id}` object.** **Partially adopted** — but as the
  *record of* a retraction rather than a restatement of it. That object carries genuinely additional
  information (when, why, by what evidence) that `status` cannot express, so it is not a duplicate.
  It lives in `corrections/`, per the README's "a normalized correction record is also appended."
  The event points at it; the event does not flag itself.
- **Soft-delete semantics (omit retracted events from the tree entirely).** Rejected: silent removal
  is exactly what the project promises not to do, and a consumer who cached the event has no way to
  learn it was withdrawn.

## Revisit when

A real editorial need appears for "withdrawn but still displayable in some contexts" — legal hold,
jurisdiction-specific restriction. That is a **new status value** with defined semantics, not a
boolean, and it would go through the governance review the README requires for status changes.
