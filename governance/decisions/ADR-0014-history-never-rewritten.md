# ADR-0014: Live repository history is never rewritten; archives are made by copy, not truncation

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

The project makes three commitments. Each is defensible. **They cannot all hold.**

**1. History is immutable and auditable.**
"History over overwrite." "Corrections never silently overwrite history." "The Git history preserves
every previous state." Rewriting history invalidates every commit SHA after the rewrite point, which
breaks every consumer's `git pull` (forcing a full re-clone), invalidates every published permalink,
invalidates every webhook `commit` reference, and desynchronizes every mirror. For an integrity
product it destroys the one property consumers were told to rely on. **A ledger that can be rewritten
is not a ledger.**

**2. `git pull` is the interface.**
The synchronization mechanism is a full-history commit DAG. Consumer cost is a function of what must
be fetched.

**3. The live repository stays bounded and fast to pull.**
"The live repository is optimized for frequent pulls." Publication runs in five-minute batches:
**288 commits/day, ~105,000 commits/year**. Each commit touches a fixed set — `latest.json`,
`latest.jsonl`, `latest.md`, six `rankings/*.json`, and one manifest, about ten files — plus every
changed event. Even with ADR-0005's determinism and ADR-0006's removal of clock-driven churn keeping
event rewrites honest, the *fixed* per-batch write set alone is ten files × 105,000 commits per year.

The tempting resolution is truncation: periodically squash or drop old history from the live repo.
That is commitment 1 sacrificed to buy commitment 3. This ADR refuses that trade and explains what
actually resolves the tension.

## Decision

**The live repository's history is append-only and is never rewritten.** No `filter-branch`, no
`git filter-repo`, no squashing of published history, no force-push to `main`. Ever. This is the
invariant; the other two commitments bend around it.

**Archives are produced by copy, not by truncation.** A quarterly archive is a **new** repository
holding a snapshot of that quarter's records — published as `git-news-archive-YYYY-qN`,
content-addressed and checksummed. Producing an archive **removes nothing** from the live repository.

**Bounding the live repo, when necessary, moves what is *current* — it does not delete what is past.**
Events leaving the active window stop being rewritten (they are already static). If the working *tree*
must shrink, files are removed by a **normal forward commit**; the history containing them remains
intact and reachable.

### The argument that makes this work: consumer cost is flat

The README already prescribes:

```bash
git clone --filter=blob:none --depth=1 https://github.com/fl-sean03/git-news.git
```

That is not incidental — **it is the mechanism that makes commitments 2 and 3 compatible without
violating 1.** With `--depth=1` the client fetches one commit's tree. With `--filter=blob:none` it
fetches blobs lazily, on demand. Neither is a function of history length.

> **A fresh shallow, filtered clone costs the same after 105,000 commits as it does today.**

And incremental `git pull` on a shallow clone fetches only the delta since the last pull — a function
of what changed, which is exactly what a news consumer wants to pay for.

So growth is real, but its incidence is **asymmetric**, and the asymmetry favours the party that
matters most:

> **Consumers pay for the present. The server pays for the past.**

The consumer case is the one this product is judged on, and it is flat.

## Consequences

- **No published commit SHA ever becomes invalid.** Webhook `commit` references, `git log -p` on an
  event file, third-party mirrors, and citations all remain valid indefinitely.
- **Server-side repository size grows without bound. This is the residual, and it is not solved here.**
  Order of magnitude, reasoning shown so it can be corrected: ~10 fixed files per batch, indented JSON
  (ADR-0005 bought readability with bytes), ~105,000 batches/year, heavy inter-commit redundancy that
  packs well. That suggests packed growth somewhere in the high-hundreds-of-MB to low-single-digit-GB
  per year range. **This build cannot measure it — nothing has published — and a more precise figure
  would be false precision.** GitHub's soft guidance (~1 GB recommended, warnings approaching 5 GB) is
  reachable within the first year or two.
- **The remedy is an owner decision and is escalated, not resolved** (guide §34.15). The options when
  it binds:
  1. **Rotate the live repo annually** (`git-news-2027`), leaving prior years as frozen archives.
     Preserves immutability; breaks the stable clone URL, which is a published interface.
  2. **Host the live repo where size is not capped and mirror a bounded view to GitHub.** Preserves
     immutability *and* the URL; adds infrastructure and an operational dependency.
  3. **Accept the size** until it actually binds.
  None is cheaply reversible, and none is an agent's call.
- **Clone commands without the flags degrade over time.** The README shows the flags but does not
  explain them — and its "Mirror the feed" section shows a bare `git clone --mirror`. A consumer who
  omits the flags will eventually have a bad experience and will blame the project. **This ADR creates
  a documentation obligation:** explain *why* the flags matter, not just show them.
- **Mirroring is full-history by definition and gets expensive.** Correct — a mirror is meant to be
  complete. Archives are the cheap path for people who want the record without the DAG.
- **A retraction removes nothing.** Retracted content stays in history permanently, by design
  (ADR-0008). The corollary is a genuine conflict rather than an oversight: **a takedown demand that
  requires actual erasure cannot be satisfied without violating this invariant.** That is an
  owner/legal question, not an engineering one, and it is flagged rather than answered. It is also
  the strongest independent argument for keeping source text out of the repository entirely
  (ADR-0013) — what was never committed never needs erasing.

## Alternatives considered

- **Periodic squash or truncation of live history.** Rejected: violates commitment 1, invalidates
  every downstream SHA, and forces every consumer to re-clone — and the benefit it buys (server size)
  is obtainable via options 1 or 2 above without breaking anything.
- **`git gc --aggressive` / better repacking as the answer.** Not an alternative. It is good hygiene
  and improves the constant factor; it does not change the growth *rate*.
- **Server-side shallow history — a repo that only ever retains N recent commits, periodically
  rebuilt.** Rejected: truncation with extra steps, and every consumer's incremental pull breaks at
  each rebuild.
- **Squash only the quarters that have been archived.** Rejected: still a rewrite of published history,
  with the added confusion that the live repo and the archive would disagree about the commit graph.
- **Batch hourly instead of every five minutes.** Real and effective: 105,000 commits/year becomes
  ~8,800. Rejected as the *default* because five-minute publication latency is a product property the
  README commits to in writing. But it is the **cheapest available lever** if size binds, it requires
  no infrastructure, and it should be the first option considered before options 1 or 2 — noted here
  so it is not overlooked in favour of something more elaborate.
- **Store event data in Git LFS or an external object store, keeping only pointers in the repo.**
  Rejected: it breaks `git pull` as a complete interface, breaks offline use, and makes the data
  dependent on a service — the opposite of "clone it, fork it, mirror it, audit it."

## Revisit when

Measured live-repository size crosses **500 MB packed**, or **before the first live publish**,
whichever comes first. The rotation-versus-mirror choice is dramatically cheaper to make *before* a
stable public clone URL exists and consumers have built against it.
