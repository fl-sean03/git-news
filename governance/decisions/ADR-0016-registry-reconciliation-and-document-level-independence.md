# ADR-0016: Registry reconciliation, and independence as a document-level fact

**Status:** Accepted — amends [ADR-0009](ADR-0009-publisher-vs-source-document.md)
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

> **Implementation state: fully implemented.** Document-level independence is load-bearing —
> `independent_source_count` is computed from document `independence_group` values, and the fixture
> corpus exercises the syndicated-copy case. The build-time reconciliation check for
> `publisher_name` and `reliability_tier` runs inside `integrity_check` and aborts publication on
> disagreement (`platform/tests/integration/test_registry_reconciliation.py`), including a test
> asserting that `independence_group` is *not* reconciled, so a future tightening cannot silently
> break the corroboration count.

## Context

Audit D4 reported that ADR-0009 is contradicted by the schema that implements it. ADR-0009 states:

> `publisher_id` is the **only** publisher-derived field it stores. `independence_group` and
> `reliability_tier` are **read from the registry at evaluation time and never copied onto a
> document.**

But `EmbeddedSource` and `SourceDocument` both *require* `publisher_name`, `reliability_tier`, and
`independence_group`, and `source.schema.json` says outright that they are denormalized. The audit
then found what looked like proof of the predicted harm: fixture document `D06` carries
`independence_group: "meridian-wire-service"` while its publisher's registry entry says
`"continental-news-syndicate"`, and computing `independent_source_count` from the registry instead
of the document changes a published trust number from 2 to 4.

Investigating that instance showed the audit was **right about the contradiction and wrong about
the instance**. `D06` is `SRC_CNS_SYNDICATED` — the fixture that exists specifically to prove
`independent_source_count` is not `len(sources)`. It is Continental News Syndicate republishing the
Meridian Wire Service story. Assigning it the originator's independence group is not drift; it is
the entire point, and computing from the registry instead would have inflated the corroboration
count by treating a syndicated copy as an independent confirmation — precisely the failure the
README's trust argument promises to prevent.

That exposes the real error, which is in ADR-0009's reasoning rather than in the code: it treats
independence as a property of the **publisher**. It is not. Independence is a property of a
**document**. Continental News Syndicate is normally its own independence group; *this particular
report* is not independent of the wire story it reproduces. A model that can only express
publisher-level independence cannot represent the most common real case, which is the one the
system exists to catch.

Two of the three fields, however, genuinely are publisher facts, and for those ADR-0009's staleness
argument stands and nothing currently enforces it.

## Decision

Split the three denormalized fields by what kind of fact each one is.

**`independence_group` is document-level and authoritative on the document.** The registry supplies
the publisher's *default*; syndication analysis may override it for a specific document. The
document value is what `independent_source_count` and confirmation ruleset v1 read. This is a
correction to ADR-0009, not a workaround.

**`publisher_name` and `reliability_tier` are publisher facts, denormalized for self-containment,
and reconciled against the registry at publication time.** They are copied because a Git-distributed
ledger must let a consumer read one event file and understand it without fetching and joining a
second file — self-containment is a distribution requirement, not a convenience. The staleness risk
ADR-0009 identified is handled by making the copy checked rather than trusted: the publisher's
integrity check fails the build when a document's copy disagrees with the registry.

**Ownership stays registry-only.** It is never copied onto a document, because unlike independence
it has no document-level meaning.

## Consequences

- The `independent_source_count` in every published event is computed from document-level
  independence groups, which is the only computation that yields a correct answer for syndicated
  copy. The number means "distinct originating reporting chains", not "distinct publishers".
- A publisher tier change no longer silently rewrites history, and no longer silently fails to: the
  build breaks until the affected documents are reconciled, which forces the change to be a visible
  governance act rather than an invisible one.
- `docs/SOURCES.md` §7's claim that `independence_group` is "a slug on the publisher record, copied
  onto each document at capture time" is now imprecise and is corrected: it is a *default* that
  syndication detection may override.
- The build gains a failure mode it did not have — a corpus whose documents disagree with its
  registry will not publish. That is intended. The alternative is publishing a trust number computed
  from two disagreeing sources of truth.

## Alternatives considered

**Implement ADR-0009 literally: join the registry at evaluation time, store only `publisher_id`.**
Rejected on two grounds. It cannot express document-level independence at all, so syndicated copies
would be counted as independent corroboration — a correctness bug in exactly the layer ADR-0009 was
trying to protect. And it makes every published event file unreadable in isolation, which defeats
the point of distributing the ledger as files in Git.

**Keep the denormalized copies and add no reconciliation.** The status quo. Rejected: ADR-0009's
staleness argument is correct for the two genuine publisher facts, and "the registry is
authoritative" is an empty claim if nothing ever compares them.

**Store both a `publisher_independence_group` and an `effective_independence_group`.** Explicit
about the override. Rejected as redundant: the publisher default is one registry lookup away, and a
second near-identical field invites consumers to read the wrong one.

## Revisit when

- Clustering ships (Phase 3) and syndication detection begins overriding independence groups
  automatically rather than from hand-authored fixtures — the reconciliation check will need to
  distinguish "overridden by detection" from "stale copy", which it currently cannot.
- The registry gains history (`sources/reliability.json`), at which point reconciliation must
  compare against the tier *as of the document's capture time*, not the current tier.
