# Contributing

Read [STATUS.md](STATUS.md) first. The README describes the system as it is intended to work; most
of it does not exist yet. Knowing which parts are real changes what is worth working on.

---

## 1. What is being accepted

| Area | State |
|---|---|
| Schemas and the data model | Active. Changes are governed — see [§5](#5-changing-a-schema) |
| Ranking methodology | Active. Governed |
| Deduplication and entity resolution | Active |
| Source adapters (connectors) | Active. **Adding a real source is separate** — see [§7](#7-proposing-a-source) |
| Documentation | Active |
| Correction review | Active — see [§8](#8-proposing-a-correction) |
| Language support | Design stage |
| Client libraries and SDKs | Not started. There is nothing to write a client against yet |
| Reliability tooling | Not started |

Before opening a pull request for anything beyond a typo, open an issue. This repository is being
built against a fixed plan ([governance/BUILD_PLAN.md](governance/BUILD_PLAN.md)), and a change that
conflicts with a pinned decision needs that conversation before it needs code.

---

## 2. Repository layout

Two artifacts in one repository, kept rigorously separate.

```text
git-news/
├── README.md  STATUS.md  CONTRIBUTING.md  SECURITY.md  FUNDING.md
├── governance/
│   ├── BUILD_PLAN.md              the plan of record; not rewritten after the fact
│   └── decisions/                 ADRs
├── docs/                          public documentation
├── schema/                        THE PUBLIC CONTRACT — JSON Schema, semver
│   └── examples/                  golden examples, CI-validated
└── platform/                      the Python system that generates the ledger
    ├── pyproject.toml
    ├── src/gitnews/
    │   ├── core/                  ids, timestamps, canonical JSON, hashing
    │   ├── schemas/               schema loader and validator
    │   ├── store/                 event store
    │   ├── policy/                status machine, confirmation ruleset
    │   ├── ranking/               features, weights, explain-rank
    │   ├── publisher/             renderers, manifest, git transaction
    │   ├── dedup/                 URL canonicalization, SimHash, MinHash
    │   ├── connectors/            connector contract + implementations
    │   └── cli/                   the `gitnews` command
    ├── fixtures/                  synthetic corpus
    └── tests/                     unit · integration · golden · adversarial · end_to_end
```

**The repository root is what consumers clone.** No operational code belongs there. `platform/` is
structured as a drop-in subtree so it can be lifted verbatim into a separate repository with no
import rewrites ([ADR-0001](governance/decisions/ADR-0001-platform-subtree.md)); keep imports inside it relative to
`gitnews`, never to the repository root.

**Generated feed data is not committed to the repository root.** Until real ingestion runs,
`latest.*`, `events/`, `updates/`, and `rankings/` stay absent. Synthetic events at the root of a
public news repository would be indistinguishable from real ones to anyone who arrived without
reading STATUS.md ([ADR-0011](governance/decisions/ADR-0011-no-synthetic-data-at-repo-root.md)).

---

## 3. Development setup

Python 3.12.

```bash
git clone https://github.com/fl-sean03/git-news.git
cd git-news

python3.12 -m venv .venv
.venv/bin/pip install -e "platform[dev]"
```

Installed editable, so `gitnews.*` imports resolve to the working tree and edits take effect
without reinstalling.

### Run the tests

```bash
cd platform
../.venv/bin/python -m pytest -q                       # everything
../.venv/bin/python -m pytest tests/unit -q            # one suite
../.venv/bin/python -m pytest tests/unit/test_core_ids.py -q
```

Golden artifacts encode exact published bytes. Regenerating them is always a deliberate act:

```bash
../.venv/bin/python -m pytest tests/golden --update-golden
```

If a golden test fails and you did not intend to change published output, that is the suite doing
its job. Read the diff before regenerating; `--update-golden` on a genuine regression silently
blesses it.

### Constraints on the environment

- **No network access in any test.** Connectors are tested against recorded fixtures. A test that
  reaches the network is not deterministic and is not accepted.
- **No new runtime dependencies** without discussion. The current set is small on purpose.
- Run with `TZ=UTC`. The suite pins `PYTHONHASHSEED` in CI and varies it in the adversarial suite,
  so a hash-ordering dependency surfaces as a failure rather than as flake.

---

## 4. Code conventions

The determinism rules are not style preferences. The Phase 1 exit gate is *byte-identical rebuilds
from identical inputs*, and each rule below is enforced by a test.

**Time and entropy are inputs, never ambient.** No `datetime.now()`, `time.time()`, `random`, or
`uuid4()` in library code. The publisher takes `build_time` as a parameter. An adversarial test
inspects the AST and fails on wall-clock calls in publisher and renderer code.

**Never iterate a set into output.** Set iteration order is not stable across processes. Use
`stable_unique()` where you would reach for a set, and `sorted_records()` for anything published.
Every published array has a declared total order in
[docs/DATA_MODEL.md §20](docs/DATA_MODEL.md#20-declared-sort-order-for-every-published-array); if
you add an array, add its order there in the same change.

**All scores go through `score()` or `clamp()`.** Three decimals, `ROUND_HALF_EVEN`. Raw float
arithmetic reaching an artifact produces `0.9300000000000001` and rewrites files whose meaning
never changed.

**All timestamps go through `format_ts()` / `validate_ts()`.** One format: RFC 3339, UTC, `Z`,
second precision, no fractional part.

**All identifiers are prefixed ULIDs** matching `ID_RE`. Identity is never derived from a headline.

**Type hints everywhere**, and `from __future__ import annotations` at the top of every module.

**Docstrings explain why, not what.** The code says what it does. A docstring earns its space by
recording the decision behind it — the constraint that ruled out the obvious alternative. Cite the
governing section or ADR where one exists. Match the tone in `platform/src/gitnews/core/`: direct,
specific, no filler.

### Tests come with the change

Every module carries unit tests alongside it. Cross-module tests live in `tests/integration`,
`tests/golden`, `tests/adversarial`, and `tests/end_to_end`. A pull request that adds behaviour
without tests will be asked for them.

Adversarial tests are worth writing deliberately: prompt-injection strings in source text that must
never reach a public artifact or alter control flow, malformed XML, hostile URLs, Unicode
direction-override characters in headlines, schema-invalid records that must be rejected at the
publication gate.

---

## 5. Changing a schema

`schema/` is the public contract. Consumers parse it. Breaking it breaks them silently, because a
JSON parser does not complain about a field that quietly stopped appearing.

**Every schema change requires a public proposal and a review period**, per the governance section
of the [README](README.md). So does any change to verification thresholds, ranking methodology,
correction policy, source inclusion rules, the archive format, or the governance model itself.

| Change | Version impact |
|---|---|
| Adding an optional field | minor |
| Adding an enum value | minor |
| Removing a field | **major** |
| Making an optional field required | **major** |
| Removing an enum value | **major** |
| Changing a field's type or semantics | **major** |
| Changing a declared sort order | **major** — it changes published bytes |

A schema pull request must include:

1. the schema change itself, in `schema/`;
2. a matching update to [docs/DATA_MODEL.md](docs/DATA_MODEL.md) — the prose companion is part of
   the contract, not commentary on it;
3. at least one example under `schema/examples/` exercising the new shape, which CI validates;
4. the `schema_version` bump;
5. a migration note for existing consumers, if the change is major.

Do not change `SCHEMA_VERSION` in `platform/src/gitnews/schemas/__init__.py` without the
corresponding schema change. The constant and the directory are one fact in two places, and they
must move together.

---

## 6. Architecture decision records

Any deviation from the design of record gets an ADR in
[`governance/decisions/`](governance/decisions/), numbered sequentially. This is a hard requirement,
not a suggestion — the value of ADR-0006 is not that freshness moved, it is that the reason it had
to move is written down where the next person will find it.

Write one when you:

- deviate from the pinned contract in [BUILD_PLAN.md §2](governance/BUILD_PLAN.md);
- change a data model decision, a published formula, or a threshold;
- pick between two defensible designs where the loser is not obviously wrong.

Structure: **Context** (the constraint), **Decision** (what was chosen), **Consequences** (what it
costs, including what got worse). An ADR that lists only benefits is not finished — it is the
tradeoff that makes it useful later.

ADRs are immutable once merged. A reversal is a new ADR that supersedes the old one; the original
stays in place. Same principle as corrections: history is not overwritten.

---

## 7. Proposing a source

Adding a real source is a governance act with a public review period, and it has **not been
performed for any publisher**. The registry is empty.

The full proposal requirements — class, tier with evidence, independence grouping, access method,
terms, robots posture, licence, declared interests — are in
[docs/SOURCES.md §8](docs/SOURCES.md#8-proposing-a-source).

---

## 8. Proposing a correction

Corrections require evidence that a **stated fact** is wrong. Disagreement with framing, emphasis,
or headline choice is not, by itself, a factual correction.

A correction proposal identifies the event, the specific field or claim, the corrected value, and a
source supporting it. Proposals that identify no specific field or supply no source are closed
without a change. The correction and retraction model is in
[docs/METHODOLOGY.md §8](docs/METHODOLOGY.md#8-corrections-retractions-and-supersession).

---

## 9. Fixture data rules

**This repository is public, and it is a news repository.** Synthetic events that read like real
news must never be mistakable for real news — not in a test file, not in an example, not in a
docstring. These rules are absolute and apply to every contribution.

**Invented entities only.** No real country, company, agency, publisher, or person appears in any
fixture, example, or documentation sample. Not as a placeholder, not as "obviously fake", not in a
comment.

The shared fixture world:

| | |
|---|---|
| Countries | `XA` Valdenia · `XB` Meridia · `XC` Kestrel Islands |
| Organizations | Valdenian Geological Institute · Meridian Ministry of Trade · Aurelian Dynamics · Northwind Semiconductor · Calder Freight Group · Kestrel Port Authority |
| Publishers | Valdenia Public Broadcasting (A) · Meridian Wire Service (A) · The Kestrel Chronicle (B) · Continental News Syndicate (B) · Trade Signal Weekly (C) · Openwire Aggregator (D) |

**Country codes are ISO 3166-1 user-assigned codes.** `XA`, `XB`, `XC` are permanently unallocated
and can never collide with a real country.

**All URLs use RFC 2606 reserved domains** — `https://vpb.example/…`, `https://mws.example/…`.
These cannot resolve. Never use a real domain, including one you own.

**Every generated artifact carries `"data_status": "fixture"`**, and every generated Markdown file
opens with a synthetic-data banner. A synthetic record that could be published without that label
is a bug regardless of what else it does correctly.

**Reuse the existing fixture world.** Do not invent a parallel cast. One shared set of entities
keeps every test legible and keeps the safety review to a single list.

---

## 10. Pull requests

- Branch from `main`. One logical change per pull request.
- Reference the issue or ADR that motivated it.
- CI must be green: the full test suite, plus validation of every file in `schema/examples/`.
- Commit subjects: imperative mood, under 72 characters.
  Machine-generated publication commits use `news: <timestamp> +n ~n !n -n` — that prefix is
  reserved for the publisher and should not appear on a human commit.
- Do not commit generated feed artifacts, `.venv/`, or anything under `platform/fixtures/` that was
  produced by a run rather than authored.

Expect review to focus on determinism, on whether published bytes changed, and on whether the
documentation moved with the code. Those are the three ways this repository breaks quietly.

---

## 11. Security

Do not open a public issue for a security problem. Reporting goes through the repository's private
advisory interface — see [SECURITY.md](SECURITY.md).

---

## See also

- [STATUS.md](STATUS.md) — what actually runs today
- [governance/BUILD_PLAN.md](governance/BUILD_PLAN.md) — the plan of record and the pinned contract
- [docs/DATA_MODEL.md](docs/DATA_MODEL.md) — the objects and their rules
- [docs/METHODOLOGY.md](docs/METHODOLOGY.md) — lifecycle, confirmation, corrections
- [docs/SOURCES.md](docs/SOURCES.md) — the registry and how to propose a source
