# ADR-0005: Byte-identical determinism is a tested invariant, not a coding style

**Status:** Accepted
**Date:** 2026-07-20
**Deciders:** development agent (orchestrator)

## Context

Guide §16.2 requires that the publisher produce byte-identical output from the same database
snapshot. It is easy to read that as engineering hygiene. It is not — it is the product.

**The diff is the interface.** The README's central claim is `git pull`, and "agents can pull only
the latest diff and understand what materially changed in the world." A diff carries signal only if
the things that change are the things that changed. Any nondeterminism — a reordered array, a float
that renders as `0.9300000000000001`, a key order that follows dict insertion — produces a diff
entry for a record whose meaning did not move. Enough of those and the consumer cannot separate news
from noise, at which point they stop reading diffs and the product has no interface left.

**Reproducibility is the audit story.** The README: "Given the same source inputs, model versions,
rules, and configuration, the resulting repository state can be reproduced." Unverified, that
sentence is decoration. Verified by a test that builds twice and compares bytes, it is the strongest
claim the project makes.

So determinism is not "nice output". It is the property that makes both the interface and the audit
claim real, and it fails silently unless something checks it.

## Decision

Every source of nondeterminism is enumerated and closed, and the closure is tested.

| Source | Control |
|---|---|
| Key order | `json.dumps(sort_keys=True)` — every write goes through `canonical_json`. |
| Float representation | All scores through `score()`: `Decimal.quantize(ROUND_HALF_EVEN)`, 3 places. |
| Array order | Every array has a **declared total sort order**, published per field in `docs/DATA_MODEL.md`, applied via `sorted_records`. Total, not partial: ties break to `id asc` so no two records ever compare equal. |
| Set / dict iteration | Banned wherever the result reaches output. `stable_unique` replaces `set()` deduplication. |
| Wall clock | `build_time` is a **parameter**. `datetime.now()` / `time.time()` in library code is a test-enforced violation — `tests/adversarial/test_no_wallclock.py` walks the AST. |
| Entropy | ULID entropy is a **parameter**. No `random`, no `uuid4` in library code. |
| Locale / timezone | One formatter: UTC, `Z`, second precision. No `strftime('%c')`, no `str(datetime)`. |
| `PYTHONHASHSEED` | Follows from the iteration ban; the suite runs under more than one seed to prove it. |
| Encoding / line endings | UTF-8, `ensure_ascii=False`, LF, trailing newline. |
| Filesystem order | `Path.iterdir()` output is sorted before it can influence anything published. |
| File paths | Partitioned by `first_seen` (guide §17.2) so a file **never moves**. A moved file is a delete plus an add in the diff, which reads as a far larger change than occurred. |

Rounding is **half-to-even**, not half-up: half-up biases a long run of roundings upward, which
across a full feed would drift importance scores high over time.

The invariant is asserted, not assumed: two builds from identical fixtures at identical `build_time`
produce byte-identical trees, across every generated file.

## Consequences

- **Every call site pays a verbosity tax.** Time and entropy are constructor arguments threaded from
  the caller down. This is more code, and it is more code in exactly the places where a shortcut is
  tempting. It is the cost of making `datetime.now()` a *testable* violation rather than a
  convention.
- **Indented JSON with sorted keys is roughly two to three times the bytes of compact JSON.** We are
  buying diff readability with repository size and bandwidth, and at ~105,000 commits/year
  (ADR-0014) it compounds. This is a deliberate trade — the stored bytes *are* the product, and a
  minified product is unreadable — but it is a real cost and it is the main contributor to the
  growth problem ADR-0014 escalates.
- **Three decimals discards precision.** Scores differing in the fourth decimal become equal, so
  genuinely tiny ranking movements are invisible. That is intended (it is what makes the ≥0.01
  `rank_changed` threshold coherent), but it means the published score is a rounding of the internal
  one, and `explain-rank` must display the **rounded** components or the breakdown will not sum to
  the published total.
- **Determinism does not extend to the model layer, and claiming otherwise would be a lie.** Any
  LLM-assisted step — claim extraction, summarization, clustering — is not reproducible from inputs
  alone. The guarantee this ADR makes is precisely scoped: *given a fixed event store, the publisher
  produces byte-identical output.* It is a property of publication, not of the whole pipeline from
  raw sources. The `provenance` block (ADR-0012) records `model` and `prompt_version` so the bound
  is legible in the data, and `docs/METHODOLOGY.md` must state this scope explicitly rather than let
  the README's broader sentence stand unqualified.
- Golden tests can assert exact bytes, so any unintended output change fails CI rather than shipping.
- Determinism composes with ADR-0006: without moving time-dependent values off the durable record,
  no build could be reproducible at all, because every file would embed its own wall clock.

## Alternatives considered

- **"Reproducible in practice," untested.** Rejected. An unenforced invariant is a false one, and
  this one degrades silently — the first symptom is a consumer complaining about diff noise.
- **Normalize at diff time with a custom differ or `.gitattributes`.** Rejected: the interface is
  `git pull` and the consumer's own tooling — `jq`, the GitHub web view, a mirror, an agent. We do
  not control any of it. Normalizing our own view does not change the bytes we shipped.
- **Compact JSON, with a formatter for humans.** Rejected: the committed bytes are what consumers
  read and diff. Optimizing the stored form for machines and asking humans to run a tool inverts the
  product.
- **Millisecond timestamp precision.** Rejected: no consumer requirement, and finer time resolution
  is strictly more churn.
- **Sort arrays only where order is semantically meaningful.** Rejected: "meaningless order" still
  produces diff lines. Every array needs a total order or none of them are safe.
- **Seed `PYTHONHASHSEED=0` and rely on it.** Rejected: it makes the build depend on an environment
  variable a consumer reproducing the build might not set, which converts a code invariant into an
  operational one.

## Revisit when

A field genuinely requires sub-second precision; or when the repository-size cost of indented JSON
is *measured* (not estimated) to outweigh the diff benefit — which is a question that cannot be
answered before real publication volume exists.
