# Methodology

How an event moves from a single unconfirmed signal to a confirmed record, what it takes to
change that record, and where the boundary sits between mechanical rules and machine judgement.

> **Status: partially implemented.** The status machine and confirmation ruleset described here are
> implemented as deterministic policy code and tested against fixtures. They have never run against
> real sources, and no live data is published. See [STATUS.md](../STATUS.md).

Ruleset version: **`confirmation-v1`**. Recorded in the `provenance` block of every event
([DATA_MODEL.md §11](DATA_MODEL.md#11-provenance)).

---

## 1. The premise

GIT News does not decide what is true. It records claims, the evidence for and against them, who
provided that evidence, how independent those providers are, and what a published rule concludes
from that arrangement. Where the evidence is thin, the record says so and keeps saying so. The
system is not permitted to resolve uncertainty by omitting it.

Two things follow.

**Every status is a function of evidence, not of editorial preference.** The rules below are
mechanical. Given the same source documents and the same ruleset version, the same statuses come
out. That is what makes the ledger auditable rather than merely public.

**Being wrong is a modelled state, not an exception.** Corrections and retractions are first-class
records with their own schema, their own files, and their own place in the update manifest. A
system that treats error as an edge case handles it badly.

### 1.1 What is not yet decided: event individuation

An **event** is a durable, versioned record of one real-world development, and everything about its
*representation* is specified — its fields ([DATA_MODEL.md §3](DATA_MODEL.md)), its identity
([ADR-0003](../governance/decisions/ADR-0003-prefixed-ulid-identity.md)), its lifecycle (§2 below), and the
guarantee that its ID survives headline changes, corrections, merges, and splits.

What is **not** specified is the decision procedure that answers *"do these two documents describe
one event or two?"* — event individuation. There is no published threshold, no similarity metric,
and no tie-breaking rule, because the clustering stage that would need them is not built. Dev guide
§10 calls this "the core technical risk" and §28's Phase 3 gate requires a labelled benchmark to
settle it; this build has neither and claims neither.

This is stated here rather than left to be discovered because the honest reading of dev guide §28's
Phase 0 gate — *"no engineer should need to guess what 'event' means"* — is that an undecided
question must be visibly undecided. An engineer can build the event object today without guessing.
An engineer cannot decide whether two reports belong to one event, and should not invent a rule and
assume it is the intended one.

Where §9 says cluster membership is "confirmed by deterministic similarity thresholds," those
thresholds are the Phase 3 deliverable, not an existing artifact.

---

## 2. Event lifecycle

```text
  source documents
        │
        ▼
  normalize · deduplicate · cluster        ── one real-world development, n documents
        │
        ▼
  claim extraction                         ── discrete checkable assertions
        │
        ▼
  evidence edges                           ── {source_id, stance, span_hash} per claim
        │
        ▼
  claim status  ◄── confirmation ruleset v1 (§4)
        │
        ▼
  event status  ◄── derivation from core claims (§5)
        │
        ▼
  importance    ◄── ranking features (RANKING.md)
        │
        ▼
  change classification (§8) ──► update manifest ──► commit
```

Each stage is deterministic given its inputs. Model assistance, where used, sits at the extraction
stages and never at the decision stages — see [§9](#9-what-models-may-and-may-not-decide).

---

## 3. Status transitions

Seven states. Any transition not listed is illegal and raises rather than being silently applied —
an illegal transition means an upstream stage produced an incoherent result, and swallowing it
would publish that incoherence.

```text
signal      → developing | dismissed | retracted
developing  → confirmed | disputed | retracted
confirmed   → disputed | resolved | retracted
disputed    → confirmed | developing | resolved | retracted
resolved    → disputed | retracted
retracted   → (terminal)
dismissed   → (terminal)
```

```mermaid
stateDiagram-v2
    [*] --> signal
    signal --> developing
    signal --> dismissed
    signal --> retracted
    developing --> confirmed
    developing --> disputed
    developing --> retracted
    confirmed --> disputed
    confirmed --> resolved
    confirmed --> retracted
    disputed --> confirmed
    disputed --> developing
    disputed --> resolved
    disputed --> retracted
    resolved --> disputed
    resolved --> retracted
    dismissed --> [*]
    retracted --> [*]
```

Four properties of this graph are deliberate.

**`signal` cannot jump to `confirmed`.** Confirmation requires corroboration, and corroboration
means the event passed through a state where more than one source was known. A direct jump would
mean the ruleset was evaluated against a single document.

**`disputed` is not terminal and not one-way.** Disagreement resolves. An event that returns from
`disputed` to `confirmed` keeps its full history, so a consumer can see that it was contested.

**`resolved` can be reopened, but only to `disputed`.** A concluded story that turns out to be
contested becomes contested again; it does not silently return to `developing`.

**`retracted` and `dismissed` are terminal, and they mean different things.** `dismissed` says the
signal never described a real development — the system should not have opened the event.
`retracted` says the event was legitimately opened and its content is now withdrawn. A retracted
event is never deleted; the file stays, `status` becomes `retracted`, and the event leaves the
active window on the normal schedule.

---

## 4. Confirmation ruleset v1

A claim moves to `verified` when **any** of the following holds.

> **R1** — at least one source with `source_type = official_primary` from a publisher with
> `reliability_tier = A`.
>
> **R2** — at least two sources in **distinct** independence groups, both from publishers with
> `reliability_tier ∈ {A, B}`.
>
> **R3** — at least one `direct_evidence` source **plus** at least one independent source from a
> publisher with `reliability_tier ∈ {A, B}`.
>
> **R4** — human review approval under documented policy.

Only edges with `stance: "supports"` count toward any rule. Tier C sources may corroborate a
narrative but never satisfy a rule; tier D sources are signal only.

### 4.1 Sensitive-domain overrides

Four domains carry asymmetric harm — a false confirmation costs far more than a delayed one:

`conflict` · `elections` · `mass_casualty` · `criminal_allegation`

For a claim in any of these domains, verification requires:

- **R1**, or
- **R2 with at least three distinct independence groups**, or
- **R4**.

**R3 alone is never sufficient in a sensitive domain.** Direct evidence — imagery, sensor data,
a document — is exactly the category most cheaply fabricated and most confidently misread, and
these are the four domains where fabrication is most likely to be attempted.

> **Sensitive-domain classification is not a stored field in schema 0.1.0.** It is determined in
> the policy layer from the event's topics and the claim's `claim_type`, which means a consumer
> reading an event file cannot currently see that a stricter bar was applied to it. That is a real
> gap in an otherwise auditable chain: every other input to a status decision is published.
> Surfacing it in the record is a v0.2 candidate.

### 4.2 What the rules assume

Each rule is only as good as the independence graph beneath it. R2 is meaningless if two
"independent" sources are the same wire copy under different mastheads. The independence model in
[§6](#6-source-independence) is therefore load-bearing for the whole ruleset, not a refinement of it.

### 4.3 Ruleset versioning

The ruleset identifier is stamped into every event's `provenance.ruleset_version`. Changing a
threshold produces a new version; it does not retroactively restate old events. A consumer
comparing two events can always tell which rules each was judged under.

Ruleset changes require a public proposal and review period — see the governance section of the
[README](../README.md).

---

## 5. From claims to event status

Event status is derived only from claims flagged `core: true`. Peripheral claims can be corrected
without disturbing the event's standing; that is the entire purpose of the flag.

| Condition on core claims | Event status |
|---|---|
| No core claims yet | `signal` |
| Core claims exist, all still `proposed` | `signal` |
| Core claims `corroborated` but none `verified` | `developing` |
| Any core claim `disputed` or `refuted` | `disputed` |
| All core claims `verified` | `confirmed` |
| All core claims `verified` and the development has concluded | `resolved` |
| Core claims `retracted`, or the record no longer supported | `retracted` |
| The signal did not describe a real development | `dismissed` |

Claim statuses are `proposed`, `corroborated`, `verified`, `disputed`, `refuted`, and `retracted`
— defined in [DATA_MODEL.md §12.2](DATA_MODEL.md#122-claim-status). `proposed` and `corroborated`
are kept distinct because "nobody has evaluated this yet" and "several sources say it but none of
them count" are different states, and an event resting on the first is weaker than one resting on
the second.

The derived status is then checked against the transition graph in [§3](#3-status-transitions). If
the derivation produces an illegal transition from the event's current state, the build fails
rather than publishing it.

### 5.1 Event confidence

```text
confidence = round(0.7 · mean(core claim confidences) + 0.3 · min(core claim confidences), 3)
           = 0.0  when there are no core claims
```

The minimum is weighted at 0.3 so that one weak core claim stays visible instead of being averaged
away by four strong ones. An event whose weakest load-bearing claim is shaky is a shaky event, and
the number should say so.

---

## 6. Source independence

Ten syndicated copies of one wire report are one source group, not ten independent confirmations.
Counting them as ten is the single most common way an automated news system convinces itself of
something false.

Every source document carries an `independence_group` slug. `independent_source_count` counts
distinct groups among documents that support at least one claim
([DATA_MODEL.md §13](DATA_MODEL.md#13-derived-fields)).

Group membership is derived from:

| Signal | What it catches |
|---|---|
| Common ownership | Outlets under one corporate parent |
| Syndication relationships | Wire subscribers republishing a feed |
| Shared reporting chains | Two outlets, one reporter or one pool |
| Direct citation | An outlet whose entire report cites another outlet |
| Common press release | Several outlets reproducing one institutional statement |
| Near-duplicate language | Text fingerprints above the syndication threshold |
| Known institutional relationships | Documented partnerships and content-sharing deals |

The first three and the last are registry facts, maintained in `sources/ownership.json` and
reviewed as a governance act. The middle three are computed per batch from the documents
themselves, by comparing each document's `normalized_text_hash`.

### The syndication threshold

Two documents are treated as near-duplicate language when their 64-bit SimHash fingerprints lie
within a **Hamming distance of 14**. Below that distance they are placed in one independence group
and count once toward `independent_source_count`.

Publishing the number matters more than the number itself: `independent_source_count` is what the
README's trust argument rests on, and a reader cannot evaluate a corroboration count without
knowing what the system considered a duplicate.

Two limitations, stated plainly rather than discovered later:

- **It is not calibrated against a labelled corpus.** Dev guide §10.3 requires exactly that
  benchmark and §28's Phase 3 gate depends on it. This build has neither and claims neither. The
  value is a conservative starting point chosen to over-group rather than under-group, because a
  false merge of two independence groups understates corroboration — a cautious error — while a
  false split manufactures corroboration that does not exist.
- **It is length-dependent in a way one constant cannot express.** The same trailing byline moves
  roughly 7 bits on a 33-shingle document and 5 on an 80-shingle one, so short documents are where
  a fixed distance is weakest. A length-normalised threshold is the obvious successor and is
  deferred to Phase 3, where it can be measured instead of guessed.

Changing this value is a governance act under the README's schema-and-methodology rule, because it
silently changes every published corroboration count.

Near-duplicate detection compares normalized text — which the repository is generally not licensed
to republish. The resolution is the boundary in
[ADR-0013](../governance/decisions/ADR-0013-fingerprints-public-text-private.md): fingerprints are public, source text is private.
See [SOURCES.md](SOURCES.md).

**Independence is directional in time.** If outlet B publishes 40 minutes after outlet A with
near-identical text, B is treated as derived from A, not the reverse. Where publication times are
equal or unreliable, both collapse into one group and neither is credited as the original.

---

## 7. Contradiction and dispute

A contradiction is a source document that asserts the negation of a claim. It is recorded as an
evidence edge with `stance: "contradicts"`
([DATA_MODEL.md §7](DATA_MODEL.md#7-evidence-edges-and-contradictions)) — not as a separate object,
and never by deleting the supporting edges.

Contradicting evidence is evaluated with the **same** ruleset as supporting evidence. Applying a
lower bar to disagreement would let a single low-tier outlet destabilize a well-sourced record;
applying a higher bar would let a well-sourced error stand.

| Supporting evidence | Contradicting evidence | Claim status |
|---|---|---|
| Meets a rule | None | `verified` |
| Meets a rule | Meets a rule | `disputed` |
| Meets a rule | Present, meets no rule | `verified`, contradiction recorded and visible |
| Meets no rule | Meets a rule | `refuted` |
| Multiple sources, meets no rule | Meets no rule | `corroborated` |
| Single source, meets no rule | Present or none, meets no rule | `proposed`, any contradiction recorded and visible |
| Not yet evaluated | — | `proposed` |

The second-to-last row is the case where nothing has been established and someone disagrees anyway.
It publishes as `proposed` rather than `disputed`, because `disputed` asserts that *both* sides have
cleared a published bar — a stronger statement than the evidence supports. Downgrading it to
`disputed` on the strength of an unqualified objection would let any single low-tier source
manufacture the appearance of a live controversy. The contradicting edge is still stored and still
visible on the claim; what it does not do is borrow authority it has not earned.

An event with any core claim `disputed` or `refuted` becomes `disputed`. It stays `disputed` until
one side clears the bar and the other does not — the system does not pick a winner on the basis of
which side has more sources, only on whether each side independently satisfies a published rule.

**Disagreement about framing is not a contradiction.** Two outlets describing the same measure as
a "restriction" and a "clarification" are not in factual conflict. Contradiction requires that both
assertions cannot hold.

---

## 8. Corrections, retractions, and supersession

Four different things, often conflated. The distinction determines which record is emitted, which
change type appears in the manifest, and which commit symbol appears in the subject line.

| | What it means | Event status | Change type | Symbol | Record emitted |
|---|---|---|---|---|---|
| **Correction** | A stated fact was wrong; the record stands, repaired | unchanged | `corrected` | `!` | `corrections/*.jsonl`, `correction_type` names the kind |
| **Retraction** | The record is no longer supported and is withdrawn | `retracted` | `retracted` | `!` | `corrections/*.jsonl`, `correction_type: "retraction"` |
| **Supersession** | A newer event object replaces this one; both preserved | `resolved` or `retracted`, `superseded_by` set | `superseded` | `~` | none |
| **Update** | New information; nothing previously published was wrong | may change | `modified` | `~` | none |

### 8.1 Corrections never overwrite silently

Three things happen together, in one commit:

1. the event file is rewritten to current state and `version` increments;
2. a correction record is appended to `corrections/YYYY-MM.jsonl` carrying `previous_value`,
   `corrected_value`, `reason`, a `correction_type`, and at least one entry in `evidence_urls`;
3. the update manifest lists the event under `corrected`.

`evidence_urls` requires at least one entry, enforced by the schema. An unevidenced correction
would let the ledger be rewritten by assertion, which is precisely what the version history exists
to prevent. `correction_type` is one of `factual`, `attribution`, `quantity`, `date`, `scope`, or
`retraction` — retractions run through the same record type so that every withdrawal sits in one
auditable stream.

Git history preserves the prior state permanently. The correction record exists so the change is
findable without walking history, and so `previous` survives even if the file is later
restructured.

### 8.2 What qualifies

A correction requires evidence that a **stated fact** was wrong. Disagreement with framing,
emphasis, headline choice, or topic assignment is not a factual correction. A correction proposal
that does not identify a specific field or claim and supply a source is closed without a change.

The proposal path is in [CONTRIBUTING.md](../CONTRIBUTING.md).

### 8.3 Removal requests

Governments, companies, and individuals may submit corrections, legal notices, or evidence. They
cannot silently alter history. Any accepted restriction is recorded as a correction record with its reason, so the fact that a
restriction exists remains public even where its subject matter is constrained. No accepted request
results in an unlogged change, and none results in a rewritten history.

Schema 0.1.0 has no per-event visibility field, so there is currently no mechanism for publishing
an event while withholding its content. Until one exists, the only outcomes available are a
correction, a retraction, or no change.

---

## 9. What models may and may not decide

Models assist with extraction. They do not decide what is true, what is important, or what gets
published. The boundary is enforced structurally — the decision stages are ordinary deterministic
code with no model in the call path — not by instructing a model to behave.

### Models may

| Task | Constraint |
|---|---|
| Propose claim text from a source document | Every claim must be traceable to a span in a specific document; the span hash is recorded. |
| Propose that two documents describe the same event | The cluster is a proposal; membership is confirmed by deterministic similarity thresholds. |
| Translate a source document | The original language is recorded; translation never becomes the evidence of record. |
| Draft a summary or headline | Bounded by length and quotation limits, validated against the schema, and never a source of new facts. |
| Suggest topic and entity tags | Values are constrained to the controlled vocabularies in [DATA_MODEL.md §12](DATA_MODEL.md#12-enumerations). |
| Propose ranking feature values | Values are clamped to `[0,1]`, and the weights that turn them into a score are fixed and published. |

### Models may not

| Prohibited | Why |
|---|---|
| Set claim or event **status** | Status is the output of the confirmation ruleset. A model deciding status makes the ruleset decorative. |
| Decide that a claim is **confirmed** | Same. Confirmation is R1–R4 evaluated over evidence edges. |
| Set or adjust **importance** or `rank_score` | Weights are published and fixed. A model that could move importance could move the feed without leaving a trace. |
| Decide **independence** between sources | Independence is registry facts plus deterministic fingerprint comparison. |
| Issue a **correction** or **retraction** | Both are governance acts with an evidence requirement. |
| Write **provenance**, identifiers, or timestamps | These are the audit trail. Generated inputs, not model outputs. |
| Introduce a fact not present in a cited source | Any claim without an evidence edge to a real document fails validation before publication. |
| Hold tools, credentials, or network access | See [SECURITY.md](../SECURITY.md). |

### The invariant

> Any published value a model influenced is (a) constrained to a validated vocabulary or numeric
> range, (b) traceable to a specific source span, and (c) stamped with `model` and
> `prompt_version` in the event's provenance block.

If a value cannot satisfy all three, a model does not produce it.

Instruction-shaped text inside a source document is data, never instruction. The prompt-injection
policy and its test coverage are in [SECURITY.md](../SECURITY.md).

---

## 10. Change classification

Every published change is classified into exactly one of ten types
([DATA_MODEL.md §9.2](DATA_MODEL.md#91-change-types)). Classification is mechanical, evaluated in
this order, first match winning:

1. Event did not exist in the previous build → **`added`**
2. `status` became `retracted` → **`retracted`**
3. A correction record was emitted → **`corrected`**
4. `superseded_by` was set → **`superseded`**
5. `merged_from` gained members → **`merged`**
6. `split_into` gained members → **`split`**
7. `status` became `confirmed` from `developing` or `disputed` → **`confirmed`**
8. Any claim, evidence edge, source, headline, or summary changed → **`modified`**
9. Stored `importance` moved by **≥ 0.01** → **`rank_changed`**
10. Anything else changed → **`metadata_only`**

The order encodes precedence: an event that is both corrected and reranked in one batch is
reported as `corrected`, because that is the change a reader needs to know about.

`metadata_only` is the one classification that does **not** increment the event's `version`. A
version bump that meant nothing would break every consumer using `(event_id, version)` for
idempotency.

**The 0.01 threshold has teeth.** An importance movement below 0.01 does not rewrite the event file
at all. Without that floor, ordinary feature drift would touch every event on every build and every
diff would be noise. See [RANKING.md](RANKING.md).

An event that leaves the active window appears under `removed` in the manifest, which is a window
transition, not a change type. Nothing about the event itself changed and its file is not rewritten.

---

## 11. Reproducibility

Given the same source documents, the same code version, the same ruleset version, and the same
build time, the publication pipeline produces byte-identical repository output. This is a tested
property, not an aspiration:

- `build_time` is an input to the publisher; wall-clock reads in publisher code fail a test that
  inspects the AST;
- every published array has a declared total sort order
  ([DATA_MODEL.md §20](DATA_MODEL.md#20-declared-sort-order-for-every-published-array));
- every score is quantized to three decimals before comparison;
- no set iteration, dict ordering, or locale-dependent formatting reaches output.

Because ranking is published separately from the durable record, reproducibility survives the
passage of time: an event file rebuilt a week later is unchanged, while the ranking that placed it
in the feed is regenerated and openly time-dependent.

---

## See also

- [DATA_MODEL.md](DATA_MODEL.md) — the objects these rules operate on
- [RANKING.md](RANKING.md) — importance, freshness, and the rank-change threshold
- [SOURCES.md](SOURCES.md) — tiers, independence groups, and the registry
- [SECURITY.md](../SECURITY.md) — prompt injection and hostile source content
- [STATUS.md](../STATUS.md) — what actually runs today
