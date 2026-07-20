# ADR-0015: Apache-2.0 for code and schemas, CC BY-NC 4.0 for published data

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** repository owner (decision), development agent (implementation)

## Context

`README.md` referenced `LICENSE-CODE` and `LICENSE-DATA` from the first commit, but neither file
existed, and the header badge linked to a third path — a bare `LICENSE` — that did not exist
either. Three different licensing stories were being told by one document and none of them were
backed by a file.

`BUILD_PLAN.md` §3.6 lists licence contents as a **stop-and-escalate** item: not a decision the
development agent may make. It was escalated. The owner directed non-commercial licensing, with
the stated intent "most permissible for personal use only, not commercial."

That instruction created three conflicts that had to be surfaced before anything was written:

1. **"Most permissible" and "non-commercial" pull in opposite directions.** A NonCommercial clause
   is strictly *less* permissive. The instruction was interpreted as: as open as possible, but
   nobody commercialises it.
2. **The README already promised the opposite, in three places.** The FAQ answered "Can I use the
   data commercially?" with "Yes." The License section named Apache 2.0 and CC BY **4.0**, both of
   which permit commercial use. The badge said CC BY 4.0. All three would become false.
3. **There is no standard non-commercial licence for code.** Creative Commons explicitly advises
   against applying CC licences to software, and no OSI-approved licence permits an NC restriction
   — NC code is not open source by definition. The nearest professionally drafted option is
   PolyForm Noncommercial 1.0.0.

The owner was given the split explicitly and chose: **data non-commercial, code Apache 2.0.**

## Decision

Dual licence, split by kind rather than by directory convenience:

| What | Licence | SPDX |
|---|---|---|
| `platform/`, `schema/`, `.github/` | Apache License 2.0 | `Apache-2.0` |
| Published ledger, `docs/`, `governance/`, `README.md`, `STATUS.md` | CC BY-NC 4.0 | `CC-BY-NC-4.0` |

Both licence files contain the **unmodified official text**, fetched from `apache.org` and
`creativecommons.org` rather than reproduced from memory. A root `LICENSE` file explains the split
and resolves the previously broken badge link; it is explanatory and non-normative, so neither
licence text had to be edited to carry scope information.

**`schema/` sits deliberately on the Apache side.** The schemas are the interface consumers build
against. An NC restriction on an interface definition would prevent anyone from writing a
commercial client, parser, or SDK for a feed that is otherwise public — which would defeat the
distribution thesis in README Principle 6 while protecting nothing of value. What has value and
warrants protection is the event ledger, and that is the part under NC.

The README was corrected in the same change: badge, FAQ answer, and License section.

## Consequences

- Commercial reuse of published event data now requires separate permission. That is the intended
  effect and the main cost: it narrows adoption, and "data licensed CC BY-NC" will deter some
  integrators who would otherwise mirror the feed.
- The project is **partially** open source. Code and schemas are; data is not. Anyone describing
  GIT News as an open-source project should say which half they mean.
- NC has a genuinely fuzzy boundary. CC BY-NC 4.0 §1(i) defines NonCommercial as use "not primarily
  intended for or directed towards commercial advantage or monetary compensation," which leaves
  real cases ambiguous. `LICENSE` says so plainly rather than pretending the line is crisp.
- Neither licence extends to third-party source material. The ledger references publisher content
  that GIT News does not own and cannot license. Only the original contribution — event records,
  structured metadata, original summaries, claim-evidence relationships — is licensed here.
- README Principle 8 ("Forkability is resilience") and the hero line "Clone it, fork it, mirror it,
  audit it, or build on top of it" now carry an unstated non-commercial qualifier for the data.
  Flagged to the owner; not silently rewritten, because that is his prose and his positioning call.

## Alternatives considered

**Apache 2.0 + CC BY 4.0, as the README originally stated.** Maximally open, no README edits,
matches the "public information infrastructure" framing. Rejected: the owner wants commercial reuse
gated.

**Non-commercial on both code and data** (PolyForm Noncommercial 1.0.0 + CC BY-NC 4.0). The most
literal reading of the instruction. Rejected by the owner after the costs were laid out: it would
make the project wholly non-open-source, bar any company from self-hosting — contradicting
`docs/SELF_HOSTING.md` and dev guide §27 — and sit against README Principles 6 and 8 and dev guide
§33.17, "a third party can mirror the system without asking for permission."

**AGPL-3.0 for code.** Permits commercial use but forces modifications open, which deters closed
commercial exploitation without an NC clause. Not chosen: it permits exactly what the owner wanted
gated, and copyleft on the platform would complicate the eventual `git-news-platform` split
(ADR-0001).

**A single licence for everything.** Simpler to explain. Rejected: code and data have genuinely
different reuse profiles, and one licence would have to be wrong for one of them.

## Revisit when

- The owner wants commercial licensing of the data, which needs a separate grant mechanism rather
  than a licence change.
- A contributor declines to contribute under this split — the first real signal that NC on data is
  costing more than it protects.
- The `git-news` naming and namespace question is resolved, since a transfer to an organisation
  would make the copyright holder a different legal entity.
