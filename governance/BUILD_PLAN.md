# GIT News — Build Plan (Phase 0 + Phase 1 + foundations)

**Authored:** 2026-07-20
**Author:** development agent (orchestrator)
**Source of authority:** `GIT_NEWS_END_TO_END_DEV_GUIDE.md` §§0–35, and `README.md` (the public contract).
**Status:** this is the plan of record for this build. It is saved before execution and is not
rewritten to match what actually happened. Deviations are recorded as ADRs in
`governance/decisions/`, and outcomes are recorded in `STATUS.md`.

---

## 0. Reading of the assignment

The dev guide describes an eleven-phase production system. Phases 2–11 depend on continuous live
ingestion, a Postgres/Temporal/S3 operational stack, human reviewers, and multi-day soak tests.
Their exit gates are, by construction, not satisfiable inside a single build session:

- Phase 2 gate: "25 approved sources ingest continuously for **seven days**".
- Phase 7 gate: "publishes automatically for **14 consecutive days**".
- Phase 6 gate: "**human evaluators** judge the top feed useful".

The guide anticipates this and states the correct starting point twice — §28 Phase 1, and §35
"First work package". §35.10 is explicit: *"Begin connector work only after this end-to-end
publication loop is correct."*

So this build delivers, to production quality:

- **Phase 0** — product and policy lock, in full.
- **Phase 1** — schemas and deterministic publication prototype, in full, to its exit gate.
- **§35** — the first work package, all ten steps, to its stated proof.
- **Phase 8 (partial)** — the CLI in local-repository mode, because §35.8 requires a consumer that
  can "inspect only the latest diff and correctly reconstruct the changes." A proof needs a prover.
- **Phase 2/3 (foundations only)** — the connector contract, one RSS connector, and the
  deterministic dedup primitives (URL canonicalization, SimHash, MinHash). These are the parts of
  ingestion and deduplication that are *pure functions*, hence testable against fixtures without a
  live network. Their phase gates are **not** claimed.

Explicitly **not** built, and **not** claimed: live ingestion, Postgres, Temporal, object storage,
the HTTP API service, the webhook/SSE relay, archives, human-review UI, SDKs, infrastructure.
`STATUS.md` will say so.

The discipline that matters most here is §34.9 — *"Do not move to the next phase if the gate is not
met."* A build that quietly claims Phase 3 because it contains a file named `clustering.py` is worse
than one that stops at Phase 1 and says so.

---

## 1. What it is supposed to look like

### 1.1 Layering

Two artifacts live in one repository, kept rigorously separate:

1. **The public ledger** (repo root) — schemas, docs, governance, and, eventually, generated event
   data. This is what consumers clone. It is machine-written in steady state.
2. **The platform** (`platform/`) — the Python system that generates the ledger. Structured as a
   drop-in subtree so it can be lifted verbatim into `git-news-platform` (guide §7.1) the moment
   Sean wants the split, with no import rewrites.

Guide §7 mandates separate repositories. I am not creating a second GitHub repository without
Sean's approval (that is an outward-facing act). The subtree preserves the *intent* — no
operational code in the consumer's clone path, clean extraction boundary — while deferring the
irreversible part. Recorded as **ADR-0001**.

### 1.2 Target tree

```text
git-news/
├── README.md                     # public contract (disclaimer kept accurate)
├── STATUS.md                     # authoritative real status
├── CONTRIBUTING.md  SECURITY.md  FUNDING.md
├── governance/
│   ├── BUILD_PLAN.md             # this file
│   └── decisions/ADR-0001..0014.md
├── docs/
│   ├── DATA_MODEL.md  METHODOLOGY.md  RANKING.md  SOURCES.md
│   ├── API.md  SUBSCRIBE.md  WEBHOOKS.md  STREAMING.md  SELF_HOSTING.md
│   └── EXAMPLE_OUTPUT.md         # clearly-labelled synthetic sample publication
├── schema/                       # PUBLIC contract, semver 0.1.0
│   ├── common.defs.json          # shared types — single source of truth
│   ├── event.schema.json         claim.schema.json      source.schema.json
│   ├── update.schema.json        webhook.schema.json    ranking.schema.json
│   ├── correction.schema.json    source-registry.schema.json
│   └── examples/                 # golden fixtures, CI-validated
└── platform/                     # → extractable to git-news-platform
    ├── pyproject.toml
    ├── src/gitnews/
    │   ├── core/         ids, timefmt, canonical JSON, hashing, determinism
    │   ├── schemas/      loader + validator
    │   ├── store/        FixtureStore (JSON-backed), StoreProtocol for Postgres later
    │   ├── policy/       status machine, confirmation ruleset, change classification
    │   ├── ranking/      features, weight profiles, explain-rank
    │   ├── publisher/    renderers, manifest, commit format, git transaction
    │   ├── dedup/        url canon, simhash, minhash, syndication detection
    │   ├── connectors/   base contract + RSS connector
    │   └── cli/          typer app → `gitnews`
    ├── fixtures/         10 source documents, 5 events, 8 scenarios
    └── tests/            unit/ integration/ golden/ adversarial/ end_to_end/
```

### 1.3 The proof this build must produce

Phase 1's exit gate, restated as an executable assertion:

> Given a fixed fixture database, repeated builds produce **byte-identical** repository output, and
> a Git diff correctly reflects added, modified, corrected, and retracted events.

That becomes `tests/end_to_end/test_publication_loop.py`, which:

1. builds the ledger from fixtures into temp repo `A`, at pinned `build_time` T1;
2. builds again from the same fixtures at the same T1 into temp repo `B`;
3. asserts `A` and `B` are byte-identical across every generated file;
4. advances the fixture store through eight scenarios, publishing each as a real commit;
5. re-reads the result **only** through the CLI (`gitnews diff`), never through the store;
6. asserts the reconstructed change set equals the known-true change set, per scenario;
7. asserts no invalid artifact was ever committed.

Step 5 is the point. If the consumer can reconstruct the truth from the diff alone, the product
works. If it cannot, nothing else matters.

---

## 2. Pinned contract

Every decision below is frozen before implementation begins. Parallel agents build against this
section verbatim. Anything not pinned here is an implementation detail the owning agent decides.

### 2.1 Identifiers

ULID, Crockford base32, 26 chars, prefixed. Guide §8.2: identity is never derived from headlines.

```text
evt_01K0A2Z6RMTH7N4J9W8G5A2M1P    event
clm_01K0A2Z6RMTH7N4J9W8G5A2M1P    claim
src_01K0A2Z6RMTH7N4J9W8G5A2M1P    source document
pub_01K0A2Z6RMTH7N4J9W8G5A2M1P    publisher (registry entity)
upd_01K0A2Z6RMTH7N4J9W8G5A2M1P    update manifest
bld_01K0A2Z6RMTH7N4J9W8G5A2M1P    publication build
```

Regex: `^(evt|clm|src|pub|upd|bld|cor)_[0-9A-HJKMNP-TV-Z]{26}$`.
(`cor_` was omitted from this line when the plan was written, though `correction.schema.json`
required it from the start and the fixture corpus emits it — corrected 2026-07-20 per audit D4 #6.)
Events carry an optional non-identifying `slug`. Fixture IDs are hand-assigned constants so golden
tests stay stable. **ADR-0003.**

### 2.2 Time

RFC 3339, UTC, `Z` suffix, **second precision, no fractional part**.
Regex: `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$`. Enforced in `common.defs.json`.

### 2.3 Determinism (guide §16.2)

- Canonical JSON: `sort_keys=True`, `indent=2`, `ensure_ascii=False`, `\n` terminator, LF endings.
  Human-readable diffs are a product feature; compactness is not.
- Every array has a **defined total sort order**, declared per-field in `docs/DATA_MODEL.md`.
  No array is ever emitted in insertion order.
- Scores are JSON numbers with **at most 3 decimals**, produced by `Decimal.quantize(ROUND_HALF_EVEN)`.
  This kills `0.9300000000000001` diff noise.
- `build_time` is an **input** to the publisher. `datetime.now()` inside publisher or renderer code
  is a test-enforced violation (`tests/adversarial/test_no_wallclock.py` greps the AST).
- No `set` iteration, no `dict` reordering, no locale-dependent formatting, no PYTHONHASHSEED
  sensitivity. **ADR-0005.**

### 2.4 Event object — deviations from guide §8.3

Three fields in the guide's sketch are wrong under the guide's own constraints. Each deviation is
formally recorded per §34's requirement.

**(a) `freshness` is removed from the event file. → ADR-0006**
Freshness decays with wall-clock time. Stored on the event it would either (i) make builds
non-deterministic, violating §16.2, or (ii) force a rewrite of every event on every 5-minute batch —
so every event appears `modified` in every diff, destroying the diff as a signal, which is the
entire product (§1.2). Resolution: the event stores `last_updated`; `freshness` is computed and
published in `rankings/*.json`, which is regenerated wholesale each build and where churn is
expected and contained. Formula published in `docs/RANKING.md`.

**(b) `change_type` moves from the event to the update manifest. → ADR-0007**
`change_type` describes a *transition*, not a durable object. `"change_type": "added"` is
meaningless on version 7. The event caches `last_change_type` as a derived convenience; the manifest
is authoritative.

**(c) `retracted: bool` is removed. → ADR-0008**
The guide represents retraction three ways: a `status` value, a `change_type`, and a boolean field.
Three representations of one fact drift. `status: "retracted"` is authoritative.

Additional pins:
- `locations[]` — ISO 3166-1 alpha-2 / 3166-2 codes **only**. Display names live in `entities[]`.
  (The README contradicts itself here: `["US"]` vs `["United States"]`.) **ADR-0004**
- `sources[]` — source *documents*, each with `publisher_id` → `sources/registry.json`. Publisher
  and document are distinct entities. **ADR-0009**
- Evidence is a **single directed edge list** on claims:
  `claims[].evidence[] = [{source_id, stance: "supports"|"contradicts", quote?, span_hash}]`.
  Sources do not carry a reciprocal `supports` array. This removes the guaranteed-drift duplicate
  edge and gives contradictions a home — the README promises contradiction records but the object
  had nowhere to put them. **ADR-0010**
- `independent_source_count` — derived, never authored:
  `|{ s.independence_group : s ∈ sources, ∃ claim c with (s, "supports") ∈ c.evidence }|`
- `schema_version: "0.1.0"` on every public record (§8.6).
- `provenance` block on every event: `{code_version, schema_version, ruleset_version, build_id,
  model?, prompt_version?}` (§2.8). Designed in now; retrofitting provenance is misery. **ADR-0012**
- File path partitioned by `first_seen` so a file **never moves**:
  `events/YYYY/MM/DD/HH/evt_*.json` (§17.2).

### 2.5 Change-type vocabulary — one enum, two projections

The README uses three overlapping vocabularies. Canonical enum (10 values, guide §8/§16.5):
`added, modified, confirmed, corrected, superseded, merged, split, retracted, rank_changed,
metadata_only`.

Commit-symbol projection (README's `+14 ~9 !2 -1`):

| Symbol | Covers |
|---|---|
| `+` | `added` |
| `~` | `modified`, `confirmed`, `superseded`, `merged`, `split`, `rank_changed` |
| `!` | `corrected`, `retracted` |
| `-` | `removed` — left the active window. Not a change type; a window transition. |

`metadata_only` changes are recorded in the manifest but contribute to **no** symbol — otherwise the
commit subject implies material change where there is none. The manifest carries all ten arrays plus
`removed`. **ADR-0007.**

### 2.6 Status machine (guide §12.2)

States: `signal, developing, confirmed, disputed, resolved, retracted, dismissed`.
Legal transitions — anything else raises:

```text
signal      → developing | dismissed | retracted
developing  → confirmed | disputed | retracted
confirmed   → disputed | resolved | retracted
disputed    → confirmed | developing | resolved | retracted
resolved    → disputed | retracted
retracted   → (terminal)
dismissed   → (terminal)
```

### 2.7 Confirmation ruleset v1 (guide §12.3)

Claim → `verified` when any of:

- **R1** ≥1 source with `source_type = official_primary` and publisher `reliability_tier = A`
- **R2** ≥2 sources in **distinct** independence groups, both `reliability_tier ∈ {A, B}`
- **R3** ≥1 `direct_evidence` source **plus** ≥1 independent source with tier ∈ {A, B}
- **R4** human review approval under documented policy

**Sensitive domains** — `conflict`, `elections`, `mass_casualty`, `criminal_allegation` — require
R1, or R2 with ≥3 distinct groups, or R4. Never R3 alone. (§15.1, §12.3.)

Event status derives from claims flagged `core: true`. Event confidence:
`round(0.7 * mean(core confidences) + 0.3 * min(core confidences), 3)`, `0.0` if no core claims.
Weighting the minimum keeps one weak core claim visible instead of averaged away (§2.5, §12.4).

### 2.8 Ranking (guide §14)

Eleven interpretable features, each `0..1`, deterministically extracted. Global profile:

```text
affected_population .13   institutional_consequence .12   security_consequence .10
geographic_scope    .09   policy_significance       .10   irreversibility       .08
economic_consequence.12   scientific_significance   .07   escalation_potential  .08
novelty             .06   persistence               .05                    Σ = 1.00
```

Penalties, both time-independent:
`confidence_penalty = 0.10 * (1 − confidence)`, `duplication_penalty = 0.05 * duplication_ratio`.

```text
importance = clamp(Σ(wᵢ·fᵢ) − penalties, 0, 1)          # on the event, time-INDEPENDENT
freshness  = 2^(−age_hours / 36)                        # rankings only, time-dependent
rank_score = clamp(importance · (0.6 + 0.4·freshness), 0, 1)   # rankings only
```

Splitting time-independent `importance` (event) from time-dependent `rank_score` (rankings) is what
makes ADR-0006 work: the durable record stays stable, the view decays.
Topic profiles reweight the same features — `science` lifts scientific_significance and novelty,
`business` lifts economic_consequence. `rank_changed` fires only when stored importance moves
**≥ 0.01**; below that the event is not rewritten. Engagement metrics are never inputs (§14.1).

### 2.9 Published projections

- `latest.json` — `{schema_version, generated_at, build_id, data_status, window, counts, events: [EventSummary]}`
  (`counts: {by_status, by_topic}` was added during implementation and is documented in
  `docs/DATA_MODEL.md`. Recorded here rather than left as an undeclared widening of a pinned
  projection — audit D4 #7. It is derived, so it cannot disagree with `events[]`.)
- `EventSummary` — pinned subset: `id, version, headline, summary, status, first_seen, last_updated,
  importance, confidence, topics, locations, independent_source_count, last_change_type, path`.
  Full `claims[]`/`sources[]` live only in event files. The README shows this projection without
  ever defining it; it is defined here.
- `latest.jsonl` — one `EventSummary` per line, identical content and sort order to `latest.json`.
- Active window — `last_updated` within **72h**, or status ∈ {`developing`, `disputed`} within **14d**.
- Sort order — `rank_score` desc, then `last_updated` desc, then `id` asc (total, deterministic).

### 2.10 Fixture-data safety — non-negotiable

This repository is public. Synthetic events that read like real news must never be mistakable for
real news.

- Every fixture entity is **overtly fictional** — invented countries, agencies, and companies. No
  real government, company, or person appears in any fixture.
- Every generated artifact carries `"data_status": "fixture"`; every generated Markdown file opens
  with a synthetic-data banner.
- Generated `latest.*`, `events/`, `updates/`, `rankings/` are **not committed to the repo root.**
  Publication targets a temporary repo (§35.7). Golden snapshots live under `platform/tests/golden/`;
  one labelled sample lives in `docs/EXAMPLE_OUTPUT.md`.
- The README's `latest.md` link stays 404 until real ingestion runs. That is the honest state, and
  `STATUS.md` says so. **ADR-0011.**

### 2.11 Security posture (guide §24)

Source content is hostile data. Applies from the first connector, not retrofitted:
XML parsed with `defusedxml`; no network in unit tests; connectors declare robots/ToS/license
metadata as required fields; no model is given tool or secret access; fetched text is never echoed
into a public artifact beyond quotation limits. **ADR-0013** covers the private-text-store boundary:
independence detection needs near-duplicate comparison, which needs text the repo may not
republish — so fingerprints are public, text stays private.

---

## 3. How it is supposed to be built

### 3.1 Orchestration shape

Contract first, authored centrally; implementation fanned out; verification adversarial.
Agents own **disjoint file sets** — no worktrees, no merge conflicts, no lock contention.

```text
WAVE 0  (orchestrator, inline)   plan · skeleton · pinned contract · toolchain
   │
WAVE 1  (2 agents, parallel)     A1 JSON schemas        A2 ADRs 0001-0014
   │                             ── contract frozen ──
WAVE 2  (7 agents, parallel)     B1 core        B2 store+fixtures   B3 publisher
   │                             B4 ranking     B5 policy           B6 dedup+connectors
   │                             B7 public docs
   │
WAVE 3  (2 agents, parallel)     C1 CLI                 C2 integration/golden/e2e tests
   │
WAVE 4  (4 agents, parallel)     D1 determinism audit   D2 gate audit
                                 D3 security audit      D4 spec-conformance audit
   │
WAVE 5  (orchestrator, inline)   fix · run full suite · STATUS/README · commit · push
```

Wave 2 agents each write their own unit tests alongside their module (§34.4 — test before feature).
Wave 3 owns cross-module tests only. Wave 4 agents are adversarial: they are told to **find the
build wrong**, not to confirm it.

### 3.2 File ownership (conflict avoidance)

| Agent | Owns exclusively |
|---|---|
| A1 | `schema/*.json`, `schema/examples/` |
| A2 | `governance/decisions/*.md` |
| B1 | `src/gitnews/core/**`, `tests/unit/test_core_*.py` |
| B2 | `src/gitnews/store/**`, `fixtures/**`, `tests/unit/test_store_*.py` |
| B3 | `src/gitnews/publisher/**`, `tests/unit/test_publisher_*.py` |
| B4 | `src/gitnews/ranking/**`, `tests/unit/test_ranking_*.py` |
| B5 | `src/gitnews/policy/**`, `tests/unit/test_policy_*.py` |
| B6 | `src/gitnews/dedup/**`, `src/gitnews/connectors/**`, `tests/unit/test_dedup_*.py`, `tests/unit/test_connectors_*.py` |
| B7 | `docs/*.md`, `CONTRIBUTING.md`, `SECURITY.md`, `FUNDING.md` |
| C1 | `src/gitnews/cli/**`, `tests/unit/test_cli_*.py` |
| C2 | `tests/integration/**`, `tests/golden/**`, `tests/adversarial/**`, `tests/end_to_end/**` |

The orchestrator owns `pyproject.toml`, all `__init__.py`, `conftest.py`, `README.md`, `STATUS.md`,
and `src/gitnews/schemas/**`. Nobody else writes them.

### 3.3 Test strategy (guide §23)

Written into the build, not bolted on:

- **unit** — URL normalization, time parsing, ID validation, canonical serialization, score math,
  status transitions, change classification, commit-message generation, SimHash/MinHash.
- **integration** — store → publisher → git; policy → status; ranking → rankings artifacts.
- **golden** — fixed fixtures assert **exact bytes** of every public artifact. Any unintended output
  change fails CI. Regenerated only via an explicit `--update-golden` flag.
- **adversarial** — prompt-injection strings in fixture source text must never reach a public
  artifact or alter control flow; malformed XML/HTML; hostile URLs; wall-clock usage in publisher
  code; unicode/RTL-override in headlines; schema-invalid records rejected at the gate.
- **end_to_end** — the §1.3 loop: publish → commit → CLI-only reconstruction.
- **failure** — git push conflict, invalid generated schema, partial write, malformed document.

CI (`.github/workflows/validate.yml`) runs the suite and validates every `schema/examples/` file.
`publish.yml` is deliberately **not** created — the README's build badge points at it, and a green
badge for a publisher that has never published would be a lie.

### 3.4 Exit-gate ledger

Wave 4 agent D2 audits each claim independently and reports pass/fail with evidence. Claims are made
in `STATUS.md` only if D2 confirms them.

| Gate | Claimed | Evidence required |
|---|---|---|
| Phase 0 | yes | ADRs 0001–0014; every §33 term defined in `docs/DATA_MODEL.md` |
| Phase 1 | yes | byte-identical rebuild; diff reflects add/modify/correct/retract |
| §35 pkg | yes | all 10 steps; 8 scenarios; schema frozen at 0.1.0 |
| Phase 8 | partial | CLI local mode only; no API, no SDKs |
| Phase 2 | **no** | needs 7-day live soak |
| Phase 3 | **no** | needs labeled benchmark at scale |
| Phases 4–7, 9–11 | **no** | not built |

### 3.5 Definition of done for *this* build

1. `pytest` green across unit, integration, golden, adversarial, and end-to-end suites.
2. Two consecutive builds from identical fixtures are byte-identical.
3. A consumer using only `git diff` + the CLI reconstructs all eight scenarios correctly.
4. Every `schema/examples/` file validates against its schema in CI.
5. No fictional event data at the repo root; every synthetic artifact labelled.
6. `STATUS.md` and the README disclaimer match reality exactly — nothing claimed that D2 did not confirm.
7. Every deviation from the guide has an ADR stating the tradeoff (§34.10).
8. Open decisions that are Sean's to make are surfaced, not silently resolved.

### 3.6 Escalation (guide §34.15)

Stop and surface rather than decide: creating GitHub repos/orgs, publishing to any package registry,
registering domains, `LICENSE-CODE`/`LICENSE-DATA` contents, adding any **real** news source to the
registry, and the eventual `git-news` naming/namespace question. None are executed in this build.
