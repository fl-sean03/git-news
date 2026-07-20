# ADR-0004: `locations[]` carries ISO 3166 codes only; display names live in `entities[]`

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The README specifies this field twice, with two different types, in one document:

- Line 316, the event model: `"locations": ["US"]`
- Line 119, the `latest.json` sample: `"locations": ["United States"]`

One of them has to be wrong. This is not a stylistic preference — a consumer writing
`jq 'select(.locations | index("US"))'` against a name-valued feed gets **zero results and no
error**, which is the worst kind of contract failure: silent, and it looks like there is no news.

Four arguments decide it in favour of codes.

**Filtering.** `gitnews search --location US` must match exactly, once. Display names are
irreducibly ambiguous — `US`, `USA`, `U.S.`, `United States`, `United States of America`, plus every
localization. Name-keyed filtering therefore requires a normalization table, which is itself a
maintained artifact that drifts, and whose failures are silent misses rather than errors.

**Internationalization.** A display name is language-dependent. The event object already carries a
`language` field, so the ledger is multilingual by design. Publishing a name in a *structural* field
commits the whole feed to one rendering language for something machines are meant to key on.

**Stability.** Country names change, and they are sometimes contested. ISO codes change far less
often. A name-valued field means a rename forces a rewrite of every historical event mentioning that
place — mass event churn with no news behind it, which is precisely the failure mode ADR-0006 exists
to eliminate, arriving through a different door.

**Validation.** `^[A-Z]{2}(-[A-Z0-9]{1,3})?$` is checkable in JSON Schema. `"United States"` is
checkable against nothing; any string passes, including a typo.

## Decision

- **`locations[]` holds ISO 3166-1 alpha-2 and ISO 3166-2 subdivision codes only.** Uppercase,
  sorted ascending, no display text.
- **Display names live in `entities[]`** as `{id, name, type: "country" | "region" | "city" | …}`,
  which is where human-facing labels belong and where a code can be carried as an attribute.
- **Renderers join.** `latest.md` and the CLI resolve codes to names for humans; the JSON never
  does.
- **Fixtures use ISO 3166-1 user-assigned codes** — `XA` (Valdenia), `XB` (Meridia), `XC` (Kestrel
  Islands). ISO guarantees user-assigned codes are never allocated to a real country, so fixture
  geography cannot collide with reality *by standard*, not by luck (ADR-0011).

## Consequences

- **A degree of duplication is accepted.** A country typically appears twice: as a code in
  `locations[]` and as a named entity in `entities[]`. This is not the drift failure that ADR-0008
  and ADR-0010 exist to kill, because the two answer different questions — `locations[]` is the
  structural filter, `entities[]` is the set of mentioned things — and only one of them is
  authoritative for filtering. The distinction that matters: they are not two representations of
  *one* fact, they are one representation each of two facts that happen to overlap.
- **`locations[]` is incomplete by design, and that must be documented.** ISO 3166 is a political
  artifact. Real events occur in places it does not name, and in places whose coding is itself
  contested. Forcing a code in those cases would make the ledger take a political position by
  data-model accident — a serious failure for a project whose credibility rests on not doing that.
  Policy: **when no code is defensible, omit from `locations[]` and carry the place in `entities[]`
  only.** `docs/DATA_MODEL.md` must state this. A field that is silently incomplete is far worse
  than one documented as incomplete, because consumers build "no location" filters on the
  assumption of completeness.
- **A bare event file is less human-readable.** `["XA"]` means nothing without the join. The
  registry of codes is small and stable, the join is local (no network), and every human-facing
  renderer performs it.
- Filtering, aggregation, and topic-by-region rankings become exact rather than fuzzy.
- The README's line 119 is wrong and is superseded by this ADR.

## Alternatives considered

- **Names only (README line 119).** Rejected: unfilterable, language-locked, unvalidatable.
- **Objects in `locations[]`: `{code, name}`.** Rejected. It makes the country's presence in
  `entities[]` redundant, and it puts the same name in two arrays that can then disagree — which
  *is* the two-representations-of-one-fact failure, unlike the accepted overlap above.
- **Names with a normalization table.** Rejected: the table is an unversioned second contract, and
  its failures are silent.
- **GeoNames or Wikidata identifiers.** Genuinely better resolution, and the right answer eventually.
  Rejected for 0.1.0: it adds an external vocabulary dependency, an entity-resolution pipeline, and
  identifiers no consumer can interpret without a lookup service. ISO codes are self-describing,
  offline, and universally understood.
- **Free-text plus codes in the same array.** Rejected outright: a heterogeneous array is
  unfilterable and unvalidatable, and combines the weaknesses of both options.

## Revisit when

The feed needs sub-national precision below ISO 3166-2 — city or facility level — which ISO does not
provide. The answer then is a separate `places[]` field with an explicitly chosen gazetteer, not an
overload of `locations[]`.
