# ADR-0009: Publisher (durable registry entity) and SourceDocument (per-URL evidence) are separate

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The README's source entry folds two entities into one:

```json
{
  "id": "src_01",
  "publisher": "Example News Service",
  "url": "https://example.com/report",
  "published_at": "2026-07-19T17:55:00Z",
  "source_type": "primary_reporting",
  "independence_group": "example-news-service"
}
```

Note that `publisher` and `independence_group` are the *same string*, one of them slugified — copied
by hand into every source record the publisher ever produces.

Two things with very different lifetimes are being stored in one object:

- A **Publisher** is durable. A masthead with an owner, a country of registration, a reliability
  tier, an independence group, a robots/ToS/licensing posture, and a correction history. It changes
  rarely, its addition is a reviewed act (guide §34.15 lists adding a real source as an escalation),
  and it must be **identical** across the thousands of documents it emits.
- A **SourceDocument** is per-URL evidence. One article, one URL, fetched once, with its own
  publication time, author, fingerprint, and retrieval metadata.

Folding them has four consequences, and the middle two are correctness bugs rather than modelling
complaints:

**1. A publisher attribute change rewrites the world.** If a publisher is downgraded from tier A to
tier B after a correction record, every event that ever cited them must be rewritten to carry the new
tier — potentially the entire active window, in one batch, with no news having occurred. This is
ADR-0006's churn failure arriving through a different door.

**2. The confirmation ruleset reads a per-document copy of a publisher-level fact.** Rules R1, R2 and
R3 all test `reliability_tier`. Stored per document, the *same publisher* can carry tier A on one
event and tier B on another, because the copies were made at different times. The verification
decision then depends on which copy the evaluator happened to read. That is a correctness bug in the
layer whose entire job is deciding what counts as confirmed.

**3. Syndication detection compares strings that drift.** "Ten syndicated copies of one wire report
count as one source group" holds only if the group key is byte-identical across all ten. Hand-copied
slugs are exactly the thing that is not — one `example-news-service`, one `example_news_service`, one
with a trailing space, and the wire story counts as three independent confirmations. Independence is
the project's central differentiator; this failure inflates confidence, silently, in the direction
that causes harm.

**4. The independence graph has no node to attach to.** The README lists seven inputs to
independence, including ownership and known institutional relationships. "Publisher A and Publisher B
share an owner" is a statement about two publishers. With no Publisher object, there is nothing for
that edge to connect.

## Decision

Two entities, two ID spaces.

**`pub_*` — Publisher**, in `sources/registry.json`:
`{id, name, homepage, owner, country, reliability_tier, independence_group, default_source_type,
robots/ToS/licence posture, …}`. One record per masthead. Reviewed. Versioned with the registry.

**`src_*` — SourceDocument**, on the event:
`{id, publisher_id, url, canonical_url, title?, author?, published_at, retrieved_at, source_type,
fingerprint, …}`. `publisher_id` is the **only** publisher-derived field it stores.

`independence_group` and `reliability_tier` are **read from the registry at evaluation time and never
copied onto a document.** A tier change becomes one diff in one reviewed file with a visible history
— which is also the auditability the README already promises ("The source registry and independence
graph are public").

`source_type` stays on the **document**, not the publisher: the same publisher can emit an official
primary release and a secondary analysis piece, and the type describes the artifact.

## Consequences

- **An event file alone no longer names its publishers.** Rendering `latest.md` or evaluating
  confirmation requires joining `sources/registry.json`. This is a real cost to the "one file, whole
  record" ergonomic. Mitigations: the registry is a single small file in the same clone (no network,
  no service), and every human-facing renderer and CLI command joins it. We deliberately do **not**
  denormalize the publisher name onto the document — a copied name is a stale name the moment a
  masthead is renamed, and it reintroduces exactly the drift this ADR removes.
- **Historical re-derivation needs the registry at the right commit, and this must be documented.**
  If a publisher's tier changes, past confirmation decisions were taken under the *old* tier.
  Recomputing an old decision against today's registry can produce a different answer than the one
  actually taken — which looks like an inconsistency in the ledger and is not one. The resolution:
  the confirmation **decision** (status, and which rule fired) is recorded on the claim at the time it
  was taken, and the registry's git history holds what the tier was. *The registry is not a time
  machine; git is.* `docs/SOURCES.md` must state this, because a consumer who assumes the registry is
  as-of-now-and-always will draw wrong conclusions about the ledger's consistency.
- **A registry edit can change future verification outcomes across the whole feed**, which is
  precisely why registry changes are governance-reviewed rather than routine.
- Independence and ownership graphs now have nodes, so `sources/ownership.json` can express real
  relations instead of string coincidences.
- Adding a real publisher remains an escalation to the owner; nothing in this build populates the
  registry with real entities (ADR-0011).

## Alternatives considered

- **One flattened entity (the README's).** Rejected on all four grounds above, of which 2 and 3 are
  outright bugs.
- **Publisher as a bare string key with no registry record.** Rejected: the tier, the group, and the
  ownership edges need attributes. A string key whose attributes live elsewhere is a registry with
  extra steps and no validation.
- **Three entities — Owner / Publisher / Document** — separating a masthead from its corporate
  parent. Rejected for 0.1.0 as premature. Ownership is modelled as an `owner` attribute plus
  `sources/ownership.json`, which covers the independence use case without a third ID space. The
  real limitation is acknowledged below.
- **Denormalize publisher name and tier onto the document "for convenience," registry authoritative.**
  Rejected: a copy that consumers can read is a copy consumers *will* read, and the read half will be
  stale. This is the same argument that removed the `retracted` boolean (ADR-0008).
- **Resolve publishers by canonical URL domain instead of an ID.** Rejected: domains are reassigned,
  a publisher can operate several, and several publishers can share one (platform hosting). Domain is
  a *hint* for resolution, not an identity.

## Revisit when

The ownership graph needs temporal validity — "Publisher X was owned by Y until date D" — which an
`owner` attribute cannot express and which real-world mergers make inevitable. That is the point to
promote Owner to an entity with its own history.
