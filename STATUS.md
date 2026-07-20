# GIT News — Status

**Current status: early development. No feed is published, and no real source has ever been read.**

_Last updated: 2026-07-20_

This file is the authoritative statement of what actually works. The README describes the target
system; this file describes the real one. When they disagree, this file is correct.

Every number below was produced by running the thing it describes. Where a dev-guide phase gate is
not met, it says so and says why — a component can be built and tested without its gate being met,
and conflating the two is the specific dishonesty this file exists to prevent.

---

## Test suite

`1748 tests` — unit, integration, golden byte-comparison, adversarial, and end-to-end.
`1747 passing`, `1 xfail` (a declared corpus coverage gap, `strict=True`). Run with
`cd platform && pytest -q`.

---

## The one thing to know

**There is no ingestion.** Not one real document has been fetched from any source, ever. Everything
that works, works against a synthetic fixture corpus of invented countries, publishers and
organisations. The publication machinery is real and tested; it has never been pointed at reality.

---

## Component status

| Component | Status | Evidence |
|---|---|---|
| Repository and README | ✅ Live | — |
| Public schemas (`schema/`, v`0.1.0`) | ✅ Frozen | 9 schemas + `common.defs.json`; 9 examples CI-validated |
| Architecture decision records | ✅ 16 recorded | `governance/decisions/` |
| Public documentation | ✅ Written | `docs/` — 10 files; unbuilt components marked "specification" |
| Core primitives (ULID, RFC 3339, canonical JSON) | ✅ Built | unit-tested |
| Editorial policy engine (status, ruleset v1, contradiction) | ✅ Built | fixture-tested |
| Ranking (11 features, profiles, explain-rank) | ✅ Built | fixture-tested |
| Deterministic publisher | ✅ Built | byte-identical rebuild + identical commit hash, reproduced independently and across `PYTHONHASHSEED` |
| `gitnews` CLI — local-repository mode | ✅ Built | 9 working commands |
| `gitnews` CLI — pull / watch / mirror / subscribe | ⬜ Stubs | exit 2, labelled not-implemented |
| Fixture corpus + scenario replay | ✅ Built | 5 events, 10 source documents, 10 scenarios, replayed as 10 commits |
| Connector contract + RSS/Atom connector | 🚧 Offline only | parses recorded fixtures; never run against the network |
| Dedup primitives (URL canon, SimHash, MinHash) | 🚧 Uncalibrated | no labelled benchmark exists |
| **Ingestion (live)** | ⬜ **Not started** | no source has been read |
| Event clustering / continuity | ⬜ Not started | the guide's "core technical risk", untouched |
| Claim extraction from documents | ⬜ Not started | fixture claims are hand-authored |
| Human review queue | ⬜ Not started | triggers are implemented; there is no queue and no reviewer |
| `latest.md` / `latest.json` / `latest.jsonl` | ⬜ Not published | generated in tests only |
| Events, updates, rankings, digests, feeds | ⬜ Not published | — |
| HTTP API | ⬜ Not started | `docs/API.md` is a specification |
| Webhook relay / SSE stream | ⬜ Not started | `docs/WEBHOOKS.md`, `docs/STREAMING.md` are specifications |
| SDKs (JS / Python / Go / Rust) | ⬜ Not started | package namespaces are unclaimed |
| Archives | ⬜ Not started | — |

---

## Phase gates

Assessed against the dev guide's stated exit criteria, not against whether code exists.

| Phase | Gate | Verdict |
|---|---|---|
| **0 — Product and policy lock** | All core terms precisely defined | **Met, with one gap declared.** `event`, `confirmed`, `source independence` and `correction` are defined in `docs/`. Event **individuation** — deciding whether two documents are one event or two — is explicitly *not* defined, and `docs/METHODOLOGY.md` §1.1 says so rather than leaving it to be discovered. |
| **1 — Schemas and deterministic publication** | Fixed fixture DB → byte-identical rebuilds; diff reflects add/modify/correct/retract | **Met.** Independently reproduced by an adversarial audit. |
| **§35 — First work package** | 10 steps, 8 scenarios, schema frozen at 0.1.0 | **Met**, and exceeded: 10 scenarios. The two extra cover `removed` (window exit, `-` in the commit subject) and `metadata_only` (which correctly produces *no* symbol) — change classes the original eight never exercised end-to-end. |
| **2 — Source ingestion** | 25 approved sources ingesting for 7 continuous days | **Not met — not attempted.** No source registry entry is real. |
| **3 — Dedup and clustering** | Benchmark thresholds; stable IDs across a multi-day replay | **Not met.** Primitives exist; no labelled benchmark, and the syndication threshold is uncalibrated. |
| **4–7, 9–11** | — | **Not met — not built.** |
| **8 — API, CLI, SDK** | Third party consumes via Git, API and CLI equivalently | **Partial.** CLI local mode only. No API, no SDKs. |

---

## Known defects and gaps

Carried openly rather than closed by assertion:

- **The syndication threshold is uncalibrated.** SimHash Hamming distance 14, chosen conservatively,
  never measured against labelled data. It is length-dependent in a way one constant cannot express.
  Published in `docs/METHODOLOGY.md` §6 with that caveat.
- **Ranking features are structurally derived, not calibrated.** No human-judgment benchmark exists,
  so "importance" means "what the published weight table computes", nothing stronger.
- **Fixture claims are hand-authored.** They are internally consistent — every claim status derives
  from its evidence under ruleset v1, and every event status from its core claims, both machine-checked
  — but no extractor produced them.
- **The fixture corpus never rewrites a headline.** Identity surviving a headline change is the
  most-cited guarantee in the design (dev guide §8.2) and is unit-tested directly, but the
  end-to-end replay, the golden bytes, and the diff-reconstruction proof all run over a corpus
  where headlines are constant. Carried as a `strict=True` xfail so it fails the moment a scenario
  rewrites one.
- **Package namespaces are unclaimed.** `@git-news` (npm), `git-news` (PyPI, crates), the Homebrew tap,
  and the `git-news` GitHub organisation are all referenced by the README and none are held.

---

## Published feed metrics

Not applicable — nothing is published. Once the publisher runs against real sources, this section
carries last successful publication, ingestion lag, source coverage, pipeline latency, webhook
delivery, archive integrity, and schema compatibility.
