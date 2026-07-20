# Ranking

How the feed is ordered, what goes into the score, and how to reproduce or replace it.

> **Status: partially implemented.** The feature set, weights, and formulas below are implemented
> as deterministic code and tested against fixtures. They have never been applied to real events,
> and no ranking artifact is published. See [STATUS.md](../STATUS.md).

---

## 1. Engagement is never an input

Not clicks, not shares, not dwell time, not comment volume, not referral traffic, not any
transformation of them. The pipeline does not collect these signals, so there is no path by which
they could enter a score.

This is a design constraint, not a preference. A ranking that optimizes attention converges on
whatever provokes it, which is uncorrelated with consequence and frequently opposed to it. GIT News
ranks by estimated consequence, computed from interpretable features that a reader can inspect and
disagree with, one at a time.

The corollary is that the feed will sometimes be less interesting than an engagement-ranked feed.
That is the intended trade.

---

## 2. Two scores, deliberately separated

| | Where it lives | Time-dependent | Churns on rebuild |
|---|---|---|---|
| the eleven features | the event's `ranking_hints` | **no** | no |
| `duplication_ratio` | the event's `ranking_hints` | **no** | no |
| `importance` | the **event** file | **no** | no |
| `freshness` | `rankings/*.json` | yes | yes |
| `rank_score` | `rankings/*.json` | yes | yes |
| `components` (the breakdown) | `rankings/*.json` | no | with the file |

```text
importance = clamp( Σ(wᵢ · fᵢ) − confidence_penalty − duplication_penalty , 0, 1 )
freshness  = 2^( −age_hours / 36 )
rank_score = clamp( importance · (0.6 + 0.4 · freshness) , 0, 1 )
```

### Why the split exists

The obvious design puts all three on the event. It does not survive contact with the product.

Freshness decays continuously. Stored on the event, it must either be recomputed and rewritten on
every publication batch — in which case **every event appears `modified` in every diff**, and the
diff, which is the entire product, stops carrying information — or it must be left stale, in which
case two builds from identical inputs produce different bytes and the determinism guarantee is
gone. Neither is acceptable.

So the durable record holds only what does not decay. Everything time-dependent is confined to nine
ranking files that are regenerated wholesale on every build, where churn is expected, bounded, and
harmless. The event says what happened and how much it matters; the ranking says where it currently
sits in the feed.

Recorded as [ADR-0006](../governance/decisions/ADR-0006-freshness-removed-from-event.md).

A second consequence: `importance` is stable enough to be a useful filter. `gitnews diff
--importance 0.70` means the same thing tomorrow as today, because the number is not silently
sliding downward as the event ages.

---

## 3. The eleven features

Each feature is a deterministically extracted value in `[0,1]`. Features are estimates of
consequence, not measurements, and they are published individually — in the event's `ranking_hints`
block — so that a disagreement can be about a specific number rather than about the result.

`ranking_hints` is **partial by design**. A feature the extractor could not determine is omitted
rather than written as `0`, because a guessed zero is indistinguishable from a measured zero and
would silently depress importance. An omitted feature contributes nothing and its weight is not
redistributed.

| Feature | Measures | 0.0 | 1.0 |
|---|---|---|---|
| `affected_population` | How many people experience a direct effect | Nobody outside the immediate participants | A population measured in hundreds of millions |
| `economic_consequence` | Magnitude of economic effect | No measurable effect | Effects at the scale of a major economy's output |
| `institutional_consequence` | Effect on the functioning or authority of institutions | No institutional bearing | An institution's powers, leadership, or existence changes |
| `security_consequence` | Effect on physical, national, or systemic security | No security dimension | Direct, large-scale threat to life or critical systems |
| `policy_significance` | Whether binding rules change | Nothing binding changes | Binding rules change for a large jurisdiction |
| `geographic_scope` | Spatial reach | One locality | Global |
| `irreversibility` | How hard the change is to undo | Trivially reversible | Permanent |
| `escalation_potential` | Probability of significantly larger consequences following | Self-contained | High probability of major escalation |
| `scientific_significance` | Advance in knowledge or technical capability | No scientific content | A result that changes a field |
| `novelty` | Whether this is new information rather than continuation | Routine continuation of a known story | Genuinely unprecedented |
| `persistence` | Expected duration of relevance | Irrelevant within a day | Consequential for years |

Two notes on what is *not* here.

**Source diversity is not a feature.** The README lists it among the ranking inputs. It enters the
score through the penalties instead — a poorly corroborated event is penalized via `confidence`,
and a heavily syndicated one via `duplication_ratio`. Making diversity an additive feature as well
would count corroboration twice.

**Confidence is not a feature.** Importance answers "how much does this matter if true";
confidence answers "how likely is it to be true". Multiplying them together would make a
well-sourced trivial event outrank a probable catastrophe. They are combined only as a bounded
penalty, and both are published separately so a consumer can weigh them differently.

---

## 4. Global weight profile

```text
affected_population        0.13
economic_consequence       0.12
institutional_consequence  0.12
security_consequence       0.10
policy_significance        0.10
geographic_scope           0.09
irreversibility            0.08
escalation_potential       0.08
scientific_significance    0.07
novelty                    0.06
persistence                0.05
                           ────
                    Σ =    1.00
```

Weights sum to exactly 1.00, so `Σ(wᵢ · fᵢ)` is itself in `[0,1]` before penalties and the clamp
is a safety net rather than load-bearing.

Changing any weight requires a public proposal and review period — see the governance section of
the [README](../README.md).

---

## 5. Penalties

```text
confidence_penalty  = 0.10 · (1 − confidence)
duplication_penalty = 0.05 · duplication_ratio
```

Both are **time-independent**, which is what allows them to live on the event alongside
`importance` without reintroducing the churn problem of [§2](#2-two-scores-deliberately-separated).

Both are bounded and small on purpose. The maximum combined deduction is 0.15. A penalty large
enough to reorder the feed would turn "we are not yet sure" into "this does not matter", and a
poorly confirmed report of something enormous still outranks a well-confirmed report of something
trivial. The penalty is a nudge toward corroborated reporting, not a veto.

`duplication_ratio` is the fraction of an event's source documents that are near-duplicates of
another document in the same set, measured by comparing `normalized_text_hash` values. Twenty
syndicated copies of one wire report inflate the apparent weight of coverage; the penalty removes
part of that inflation, and `independent_source_count` lets a consumer see the rest.

Both penalties are published as **negative contributions** in a ranking entry's `components`, so
the breakdown sums to the published importance and the arithmetic can be checked rather than
trusted.

---

## 6. Freshness

```text
freshness = 2^( −age_hours / 36 )
age_hours = hours between last_updated and build_time
```

A 36-hour half-life: an event that has not moved in 36 hours carries half the freshness of one
that just changed.

| Age | Freshness |
|---:|---:|
| 0 h | 1.0 |
| 6 h | 0.891 |
| 12 h | 0.794 |
| 18 h | 0.707 |
| 36 h | 0.5 |
| 72 h | 0.25 |
| 144 h | 0.062 |

Exponential rather than a step function or a linear ramp: freshness should be continuous, so a
small change in age never produces a discontinuous jump in ordering, and it should never reach
zero, so an old but overwhelmingly important event does not vanish from the feed entirely.

The clock starts at `last_updated`, not `first_seen`. A four-day-old story that developed an hour
ago is fresh news. A four-day-old story that has not moved is not.

---

## 7. Rank score

```text
rank_score = clamp( importance · (0.6 + 0.4 · freshness), 0, 1 )
```

The multiplier ranges over `[0.6, 1.0]`. Freshness can suppress a stale event's position by at most
40%; it can never promote an unimportant one. The floor of 0.6 means an event with importance 0.9
that has not moved in a week still outranks a brand-new event with importance 0.5:

```text
0.9 · (0.6 + 0.4 · 0.039) = 0.554     vs.     0.5 · 1.0 = 0.5
```

where `0.039` is `2^(-168/36)`, the freshness of an event last updated one week ago under the
36-hour half-life pinned in §6.

That is the intended behaviour. A recency-dominant feed forgets consequential things while they are
still consequential.

`rank_score` is computed from the **published, quantized** `importance` and `freshness`, so a
consumer recomputing it from the values in a ranking file gets exactly the value in that file.

---

## 8. Topic profiles

Nine profiles: `global`, plus one per topic. The same eleven features, reweighted — never a
different feature set, so a score stays comparable across profiles. A development can rank first in
`science` and not appear in the top fifty globally; that is the point of having profiles rather
than one list with filters.

Every profile sums to exactly 1.00. Bold marks each profile's heaviest feature.

| Feature | global | technology | science | business | politics | world | security | health | climate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `affected_population` | **0.13** | 0.09 | 0.10 | 0.10 | 0.12 | **0.18** | 0.13 | **0.24** | 0.16 |
| `economic_consequence` | 0.12 | **0.16** | 0.08 | **0.26** | 0.08 | 0.07 | 0.05 | 0.05 | 0.07 |
| `institutional_consequence` | 0.12 | 0.10 | 0.06 | 0.13 | **0.20** | 0.09 | 0.10 | 0.07 | 0.04 |
| `security_consequence` | 0.10 | 0.07 | 0.05 | 0.03 | 0.07 | 0.14 | **0.24** | 0.01 | 0.02 |
| `policy_significance` | 0.10 | 0.10 | 0.07 | 0.11 | 0.19 | 0.07 | 0.08 | 0.10 | 0.10 |
| `geographic_scope` | 0.09 | 0.05 | 0.07 | 0.07 | 0.09 | 0.15 | 0.08 | 0.09 | 0.12 |
| `irreversibility` | 0.08 | 0.07 | 0.09 | 0.07 | 0.09 | 0.10 | 0.10 | 0.11 | **0.20** |
| `escalation_potential` | 0.08 | 0.03 | 0.05 | 0.04 | 0.08 | 0.12 | 0.16 | 0.08 | 0.05 |
| `scientific_significance` | 0.07 | **0.16** | **0.22** | 0.05 | 0.01 | 0.02 | 0.01 | 0.15 | 0.09 |
| `novelty` | 0.06 | 0.12 | 0.14 | 0.06 | 0.02 | 0.02 | 0.01 | 0.04 | 0.01 |
| `persistence` | 0.05 | 0.05 | 0.07 | 0.08 | 0.05 | 0.04 | 0.04 | 0.06 | 0.14 |
| **Σ** | **1.00** | **1.00** | **1.00** | **1.00** | **1.00** | **1.00** | **1.00** | **1.00** | **1.00** |

Penalties, the freshness formula, and the `rank_score` combination are identical across profiles.
Only the feature weights change.

Each profile's full weight table is also written **into** its ranking artifact, in the `weights`
field. A ranking file therefore explains itself: the score, the per-feature `components` that
produced it, and the weights that combined them all travel in one document, and none of it requires
consulting this page to verify.

An event appears in a topic ranking when the corresponding tag is in its `topics[]`. Membership is
by tag, not by a single primary topic, so one event may appear in several rankings at different
positions.

*The eight topic profiles are fixed in this document. The pinned contract specifies the global
profile numerically and names only the direction of the science and business profiles; the
remaining six are decided here, following the same rule — lift the features the topic exists to
surface, and take the weight from the features least diagnostic within it.*

---

## 9. The rank-change threshold

An event is rewritten for a ranking reason only when its stored `importance` moves by **≥ 0.01**.
Below that, the event file is not touched and no `rank_changed` entry appears in the manifest.

Without a floor, ordinary feature drift would rewrite most events on most builds, every diff would
be dominated by third-decimal movement, and `git diff` would stop being a usable summary of what
changed in the world. 0.01 is comfortably above the 0.001 quantization step, so the threshold is
about materiality and not about floating-point noise.

Position in a ranking file changes freely and continuously — ranking files are regenerated whole.
The threshold governs only whether the *durable event record* is rewritten.

---

## 10. Worked example

```bash
gitnews explain-rank evt_01K0A2Z6RMTH7N4J9W8G5A2M1P
```

```text
importance: 0.6
├── institutional consequence  0.91 × 0.12 = +0.109
├── economic consequence       0.88 × 0.12 = +0.106
├── policy significance        0.86 × 0.10 = +0.086
├── affected population        0.62 × 0.13 = +0.081
├── geographic scope           0.55 × 0.09 = +0.050
├── novelty                    0.78 × 0.06 = +0.047
├── security consequence       0.40 × 0.10 = +0.040
├── escalation potential       0.45 × 0.08 = +0.036
├── persistence                0.60 × 0.05 = +0.030
├── irreversibility            0.35 × 0.08 = +0.028
├── scientific significance    0.10 × 0.07 = +0.007
├── confidence penalty         0.91        = -0.009
└── duplication penalty        0.20        = -0.010

rank_score: 0.584
├── importance                             0.6
├── freshness   2^(-3.5/36)                0.935
└── rank_score  0.6 × (0.6 + 0.4 × 0.935)  0.584
```

Arithmetic, in full:

```text
Σ(wᵢ·fᵢ)            = 0.6187
confidence_penalty  = 0.10 × (1 − 0.91) = 0.009
duplication_penalty = 0.05 × 0.20       = 0.010
importance          = clamp(0.6187 − 0.009 − 0.010) = 0.5997 → 0.6
freshness           = 2^(−3.5/36)                            → 0.935
rank_score          = clamp(0.6 × (0.6 + 0.4 × 0.935)) = 0.5844 → 0.584
```

Every number above is published. The feature values come from the event's `ranking_hints`; the
weighted contributions and the two penalties are the thirteen required keys of `components` in the
ranking entry. Nothing in this breakdown requires trusting the CLI — the same arithmetic can be
done from the two files.

Feature rows are ordered by weighted contribution descending, then feature name ascending — so the
first line is always the largest reason the event ranks where it does. Penalties follow, and are
signed.

`0.5997` is published as `0.6`, not `0.600`: quantization bounds precision at three decimals, and
trailing zeros are dropped because `0.600` and `0.6` are the same JSON number. See
[DATA_MODEL.md §19](DATA_MODEL.md#19-score-quantization).

> The event above is fixture data — an invented ministry in an invented country. See
> [SOURCES.md](SOURCES.md).

---

## 11. Running your own ranking

The event data is independent of the default rankings. `importance` is stored, but every input to
it is published, so the score can be recomputed, replaced, or ignored.

To rank the corpus yourself:

1. read the event files under `events/` — they carry claims, sources, confidence, and the full
   `ranking_hints` feature vector each event was scored on;
2. apply your own weights, features, or model;
3. ignore `rankings/*.json` entirely.

Nothing in the repository requires you to accept the weights in [§4](#4-global-weight-profile).
Publishing them, rather than describing them, is what makes disagreement possible.

---

## 12. Governance

Ranking methodology is one of the changes that requires a public proposal and review period, per
the governance section of the [README](../README.md). That covers the feature set, the weights, the
penalty coefficients, the freshness half-life, and the rank-change threshold.

**No sponsor, donor, government, company, or publisher can purchase ranking priority.** There is no
mechanism for it: the weights are in this file, the features are in the event record, and the
arithmetic is reproducible from published values by anyone who clones the repository. See
[FUNDING.md](../FUNDING.md).

---

## See also

- [DATA_MODEL.md](DATA_MODEL.md) — where `importance`, `freshness`, and `rank_score` are stored
- [METHODOLOGY.md](METHODOLOGY.md) — confidence, change classification, and the model boundary
- [SOURCES.md](SOURCES.md) — independence groups and the duplication ratio
- [STATUS.md](../STATUS.md) — what actually runs today
