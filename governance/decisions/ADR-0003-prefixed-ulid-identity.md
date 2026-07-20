# ADR-0003: Identity is a prefixed ULID, never a headline-derived slug

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The README's worked example uses `evt_20260719_us_semiconductor_export_rules`. It is readable,
greppable, and guessable, and those are real virtues in a public data product. It is also wrong in
three independent ways, each of which is sufficient on its own.

**1. Headlines change; the ID would have to lie or move.**
The README promises "canonical event IDs that persist across updates," and its own example object
carries `"version": 7`. A slug derived from the headline is a snapshot of one version's wording. If
the headline is corrected — the rule turns out to be a *proposal* rather than a revision, or the
scope was misread — then either the ID contradicts the record, or the ID changes. A changed ID
breaks every stored consumer reference, every webhook replay by ID, every `supersedes` pointer, and
every permalink. Corrections are a first-class feature here (Principle 5); an identity scheme that
breaks under correction is disqualified by the product's own premise.

**2. The date component encodes a mutable field.**
`20260719` is `first_seen`. `first_seen` is not stable: `merged` is a supported change type, and
merging an earlier cluster into a later event legitimately moves `first_seen` **earlier**. The ID
then disagrees with the field it was derived from, and the file's path partition (guide §17.2,
partitioned by `first_seen` so files never move) disagrees with both.

**3. A slug is unreviewed extracted text in a public filename.**
The headline is derived from hostile third-party input. Putting it in an identifier puts it in file
paths, URLs, log lines, and commit messages — a normalization and injection surface (guide §24), and
a content-policy surface (guide §25.1) where source wording ends up republished as structure. Slugs
also collide: two distinct events with similar headlines on one day need a disambiguating suffix,
which is a counter, which reintroduces central allocation and ordering — the problems the slug was
supposed to avoid.

Guide §8.2 states the rule directly: identity is never derived from content.

## Decision

```text
^(evt|clm|src|pub|upd|bld)_[0-9A-HJKMNP-TV-Z]{26}$
```

A ULID (48-bit millisecond timestamp + 80 bits entropy), Crockford base32, uppercase, 26 characters,
prefixed with a three-character type tag and an underscore:

```text
evt_  event            clm_  claim              src_  source document
pub_  publisher        upd_  update manifest    bld_  publication build
```

Events additionally carry an optional **`slug`** — non-identifying, free to change, used for URLs
and human reference. Nothing keys on it, nothing joins on it, and it is not unique by contract.

**Why ULID rather than a random UUID.** Lexicographic order equals creation order. Every array in
the published contract terminates its sort with `id asc` (per the pinned sort orders), and with a
ULID that final tiebreak is not merely deterministic — it is *meaningful*, ordering ties by when the
record was minted. Crockford base32 omits `I`, `L`, `O`, `U`: no visual ambiguity when read aloud or
transcribed, and no accidental words. Fixed 26-character width keeps JSONL manifests column-aligned
and makes truncation bugs obvious.

**Why the prefix.** An identifier travels alone — as a CLI argument, a webhook field, a log line, a
URL segment. `clm_…` passed where `evt_…` was expected fails loudly at `validate_id(v, "evt")`
instead of silently returning an empty lookup three layers down. It also makes greps typed and makes
a raw ID self-describing to a human who has no schema at hand.

**Fixture IDs are hand-assigned constants.** Minting requires a timestamp and entropy, both of which
are caller-supplied inputs (ADR-0005). Fixtures pin them so golden tests are byte-stable.

## Consequences

- **IDs are unreadable, and this is a real cost paid daily.** `evt_01K0A2Z6RMTH7N4J9W8G5A2M1P` tells
  a human nothing about the event. The README's slug genuinely reads better in a demo, in a
  screenshot, and in a `git log` line. Mitigations: the `slug` field, the `path` field on
  `EventSummary`, `headline` in every summary projection, and `gitnews event <id>`. None of these
  make a raw directory listing pleasant. We are trading demo legibility for referential integrity,
  and the trade is only worth making because corrections are central to the product.
- **A ULID discloses its mint time** in the first 10 characters. Deliberate, and harmless here — the
  timestamps are published anyway.
- **Collision safety is probabilistic, not structural.** 80 bits of entropy per millisecond is
  overwhelmingly sufficient for a single publisher. It is *not* a guarantee under concurrent
  minting by multiple publishers, which is the revisit trigger below.
- Sorting `events/` lexicographically sorts by creation time for free, in any tool, with no schema
  knowledge.
- The README's example ID appears throughout its command samples and must be read as illustrative
  only. `docs/DATA_MODEL.md` states the real format.

## Alternatives considered

- **Headline slugs (the README's).** Rejected on all three grounds above.
- **UUIDv4.** Rejected: no ordering semantics, so the final sort tiebreak becomes arbitrary; 36
  characters with hyphens; no type information.
- **UUIDv7.** The closest competitor — also time-ordered, and a formal standard where ULID is a
  community spec. Rejected for Crockford base32 (case-insensitive, unambiguous glyphs, no hyphens)
  and the fixed 26-character width. This is a preference, not a correctness argument; UUIDv7 would
  have been an acceptable choice.
- **Content hash of the event (`evt_sha256:…`).** Rejected decisively: the content changes on every
  version, so the identity would change on every version — a maximally severe form of failure 1.
- **Sequential integers.** Rejected: requires a central allocator (a coordination point and a single
  point of failure), leaks total event volume, and merges/splits leave gaps that readers will
  interpret as suppression.
- **Slug as primary with a ULID alias.** Rejected: two identifiers where one is unstable means
  consumers pick the readable one, and the failure surfaces later and worse.

## Revisit when

Schema 1.0; or the moment a second publisher instance mints identifiers concurrently — at which
point the entropy field needs a node component so collisions become structurally impossible rather
than merely improbable.
