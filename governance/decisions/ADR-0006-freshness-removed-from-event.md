# ADR-0006: `freshness` is removed from the event object and published in `rankings/` instead

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

> **This is a formal deviation from guide §8.3**, recorded as guide §34 requires. The guide's event
> sketch lists `freshness` alongside `importance` and `confidence`; the README reproduces it
> (`"freshness": 0.97`). That field cannot exist on the event under the guide's own constraints.
> This ADR argues why, and what replaces it.

## Context

The formula is `freshness = 2^(−age_hours / 36)`, and `age_hours` is measured against *now*.

That single fact settles the design, because it means **freshness is not a property of the event.**
It is a property of the pair *(event, observation time)*. Three scores sit next to each other in the
guide's sketch and look alike, but they are not alike: `importance` and `confidence` are functions of
the event's evidence, and `freshness` is a function of the clock.

Putting a function of the clock into a file whose entire purpose is durability admits exactly two
implementations. Both are fatal.

### Outcome A — recompute freshness on every build

Publication runs in **five-minute batches** (README FAQ): 288 builds a day, ~105,000 a year. With a
36-hour half-life, a five-minute step changes freshness by roughly 0.16% — comfortably enough to move
the third decimal across most of the decay curve, which is the precision at which scores are
published (ADR-0005). So on most builds, most active events get a **rewritten file for a field that
tracks nothing but elapsed time**. The consequences cascade:

- **Every such event appears in `git diff HEAD@{1}..HEAD`.** The consumer asks "what changed in the
  world?" and receives several hundred events whose answer is "nothing; the clock advanced."
- **The update manifest is forced into an unresolvable choice.** Either it lists those events —
  drowning the two real corrections in eight hundred decay entries — or it omits them, in which case
  the manifest disagrees with the tree. That second option breaks the guide §35.8 proof directly:
  the CLI must reconstruct the change set *from the diff alone*, and it cannot do that if the tree
  contains changes the manifest denies.
- **The commit subject stops meaning anything.** `news: 2026-07-19T18:40Z +14 ~9 !2 -1` becomes
  `~800`, every five minutes, forever.
- **The README's own example breaks.** "Track an event across versions" is
  `git log -p -- events/2026/07/19/evt_….json`. Under Outcome A that command returns a wall of
  freshness-only revisions with the actual correction buried somewhere inside them. The feature the
  README advertises to demonstrate auditability is the feature this destroys first.
- **Repository growth becomes a function of decay arithmetic rather than of news.** At 288 builds a
  day this is the dominant write volume in the system — bytes spent on nothing.

The product is the diff. Outcome A does not make the diff slower or larger; it makes the diff
**meaningless**. That is not a performance regression, it is a product failure.

### Outcome B — write freshness once and let it go stale

Then the field is wrong nearly always, and wrong in the most damaging available way: it *looks*
right. A consumer reading `"freshness": 0.97` on a three-day-old event has been actively misled by a
number the ledger published and stands behind.

It also fails the determinism gate. To write it "once" you had to read the clock during a build, so
two builds from the same store produce different bytes and Phase 1's exit gate fails. Pinning
`build_time` (ADR-0005) does not rescue it — it makes the build reproducible while making the stored
value an artifact of a build parameter rather than of the world. Same lie, with a deterministic mask
on.

There is no third implementation that keeps the field on the event. The two constraints — durable
records and a five-minute cadence — are both non-negotiable, and `freshness` on the event is
incompatible with their conjunction.

## Decision

**`freshness` does not appear in the event object.**

The event stores `first_seen` and `last_updated` — the time-independent facts from which freshness is
derivable by anyone, in one line, using a formula published in `docs/RANKING.md`.

`freshness` and `rank_score` are computed at build time and published **only in `rankings/*.json`**
and in the `latest.*` projections, which are regenerated wholesale on every build and where churn is
expected, bounded, and confined to a handful of files.

The general rule this establishes — and the reason this is an ADR rather than a footnote:

> **A time-dependent value never lives on a durable record. It lives in a view.**

Applied concretely, this is the split that makes everything else work:

```text
importance = clamp(Σ(wᵢ·fᵢ) − penalties, 0, 1)        # ON THE EVENT   — time-INDEPENDENT
freshness  = 2^(−age_hours / 36)                      # IN RANKINGS    — time-dependent
rank_score = clamp(importance · (0.6 + 0.4·freshness), 0, 1)   # IN RANKINGS — time-dependent
```

`importance` is a function of the event's features and evidence only. It changes when the **world**
changes, never when the clock advances. That is what lets `rank_changed` fire on real movement
(≥ 0.01 stored importance) rather than on decay, and it is why the event file can sit untouched for
days while the ranking that references it moves every build.

The same rule explains why `latest.json` carries `generated_at` and events carry no "now".

## Consequences

- **A bare event file carries no freshness.** A consumer reading one event in isolation gets
  `last_updated` and computes the rest. This is a genuine ergonomic loss for the
  read-one-file-and-render case. It is mitigated by publishing the formula rather than hiding it —
  the decay is not a black box — and by `latest.json` / `rankings/*.json`, whose `EventSummary`
  projections are built at a single instant and carry the precomputed values for consumers who want
  them.
- **`rankings/*.json` churns on every build, by design.** That is the containment: roughly six files
  (global plus topic profiles) instead of thousands of events. They are regenerated in full rather
  than patched, and their diff means "the ordering changed," which is a legitimate signal and exactly
  what `rank_changed` describes.
- **Ranking diffs are noisy and will stay noisy.** A consumer who diffs `rankings/global.json`
  between builds sees movement almost every time. Accepted, because it is *contained* and because
  the **manifest — not the rankings — is the change interface.** Consumers are directed to
  `updates/` for "what changed," and to `rankings/` for "what is currently on top."
- **Two consumers computing freshness at slightly different moments get slightly different numbers.**
  Correct and unavoidable; freshness is observation-relative. Making that visible is better than
  pretending a stored number was universal.
- **The rule generalizes for free.** Any future time-dependent score — decay-weighted source
  recency, trend velocity, "still developing" heuristics — inherits this decision without needing a
  new one.
- The README's `"freshness": 0.97` in the event model is superseded by this ADR.

## Alternatives considered

1. **Store freshness and rebuild every batch** (the guide's literal reading). Rejected — Outcome A.
   Worth naming that this is the option that *looks* most faithful to the guide and is the most
   destructive available; fidelity to a field list is not fidelity to the guide's actual constraints.
2. **Store freshness, refresh on a coarser schedule (hourly, daily).** Rejected: it reduces the churn
   without removing it — still thousands of no-op event rewrites per day — and it makes the value
   *systematically stale by up to the refresh interval*. That is the worst of both: noisy **and**
   wrong, where Outcome A was at least only noisy.
3. **Store freshness but hide it from diffs** via `.gitattributes` or a custom diff driver. Rejected:
   we do not control the consumer's differ, `jq`, the GitHub web view, a mirror, or an agent parsing
   raw JSON. Suppressing a field in one renderer does not remove it from the bytes, the history, or
   the repository size. It hides the symptom from ourselves only.
4. **Bucket freshness coarsely** (`fresh | recent | aging | stale`) so it changes rarely. Rejected on
   two counts. It still changes, so it still rewrites events — just less often and at *arbitrary*
   moments, since a bucket-boundary crossing rewrites an event for no editorial reason whatsoever.
   And it discards the resolution ranking actually needs, so `rankings/` would compute the real value
   anyway — leaving two representations of one quantity, which is the precise failure ADR-0008 and
   ADR-0010 exist to eliminate.
5. **Publish no `rank_score` at all; make every consumer apply their own decay.** Partially rejected.
   Consumers *can* run their own ranking — that is an explicit product promise — but the default
   ordering is something the project stands behind, and forcing every consumer to reimplement it to
   see the feed as intended would be hostile. So `rank_score` is published; it simply lives in the
   view rather than on the record.
6. **Keep `freshness` on the event and abandon byte-identical determinism.** Rejected: determinism is
   Phase 1's entire exit condition and the foundation of the reproducibility claim. Trading it for
   one convenience field is not a close call.

## Revisit when

The publication cadence changes by an order of magnitude — a daily-batch ledger has a completely
different churn calculus and might tolerate stored decay. Or if a consumer requirement emerges that
`last_updated` genuinely cannot serve. Even then the answer is a **view**, generated per consumer,
not a field on the durable record.
