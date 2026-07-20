# ADR-0001: Platform lives as a `platform/` subtree, not a separate repository

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Guide §7 mandates two repositories: `git-news` (the public ledger consumers clone) and
`git-news-platform` (the Python system that generates it). The reasoning is sound and worth
restating, because this ADR defers the split without disputing any of it:

- **Clone weight.** Consumers are told to `git clone --filter=blob:none --depth=1`. Operational
  code in that path is bytes they fetch and never execute.
- **Licence boundary.** Code is Apache-2.0; data is CC BY 4.0. Two licences in one tree are
  expressed by directory convention, which is weaker than by repository.
- **Blast radius.** The publisher holds credentials and eats hostile input (guide §24). The ledger
  holds none and is world-readable. Different security postures want different repositories.
- **Cadence.** The ledger commits every five minutes, machine-written. The platform commits when a
  human changes it. Mixing them makes `git log` on either one useless.

Against that: **creating a GitHub repository is an outward-facing, irreversible act.** It claims a
namespace, creates a public artifact under the owner's account, and requires decisions about org,
visibility, permissions, and secrets that belong to Sean. Guide §34.15 lists repository creation
among the things an agent stops and surfaces rather than executes.

There is also a build-local argument. During this phase the schema and its only consumer change in
the same edit. A cross-repository split now would mean either a version-pinning dance on every
schema change or a vendored copy that drifts within hours.

## Decision

One repository. The platform lives at `platform/` as a **self-contained, extraction-ready subtree**:

- its own `pyproject.toml`, its own `src/gitnews/` package root, its own `tests/`;
- no import path reaches above `platform/`;
- no code reads or writes the repository root — the publisher writes to a **target path passed in
  by the caller**, which is what makes ADR-0011's temp-repo publication possible at all;
- extraction is `git subtree split --prefix=platform` (or a plain directory copy) with **zero import
  rewrites**.

The boundary is enforced by structure, not by intention. If it holds, the split is a mechanical
operation whenever Sean wants it.

## Consequences

- **Consumers currently clone the platform.** `--filter=blob:none --depth=1` reduces this to the
  current tree rather than all history, but it does not remove it. This is a real cost paid every
  day until extraction.
- **The extraction gets more expensive the longer it waits, and in a way that is not recoverable.**
  Once the ledger is published to a public remote, every platform blob committed before extraction
  is in the ledger's history *permanently*. `git subtree split` moves the files out of `HEAD`; it
  does not remove them from history, and removing them from history would violate ADR-0014. So the
  clone-weight cost of deferring is not undone by extracting later — only new commits get cheaper.
  This is the strongest argument for extracting **before** the first live publish, and it is why
  that is the revisit trigger.
- **The licence boundary is directory-shaped.** `LICENSE-CODE` and `LICENSE-DATA` must name paths
  explicitly, because the repository boundary is not doing that work.
- **CI needs path filters** so a docs edit does not run the full platform suite and a platform edit
  does not look like a ledger publication.
- No premature namespace claim; no cross-repo version skew during a phase where the contract moves
  hourly; one clone for the whole build.

## Alternatives considered

- **Create `git-news-platform` now.** Rejected: outward-facing and owner-reserved (guide §34.15),
  and it would fragment a build where schema and publisher change in the same commit.
- **Keep the platform private, publish only generated artifacts.** Rejected: a public ledger with a
  closed generator cannot support the README's "audit it" claim or guide §35 reproducibility. The
  method has to be inspectable for the output to mean anything.
- **Permanent monorepo, no split intended.** Rejected: guide §7 is a considered position, and the
  clone-weight problem strictly worsens as history accumulates.
- **Git submodule.** Rejected: submodules make shallow filtered clones *worse*, and a consumer who
  forgets `--recurse-submodules` gets a silently incomplete tree — the opposite of the goal.
- **Vendor the platform into the ledger as a release artifact (wheel).** Rejected: a binary blob in
  the tree is less auditable than source and still occupies the clone path.

## Revisit when

**Before the first live publish to a public remote.** That is the last moment the split is cheap,
for the history reason above. Also revisit if the platform acquires a dependency, a credential, or a
service surface that should never sit in a repository consumers are told to clone.
