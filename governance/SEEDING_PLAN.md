# GIT News — Seeding Plan

**Authored:** 2026-07-20
**Status:** proposed. Not executed. Steps S3 onward require the owner's approval.
**Companion to:** [`BUILD_PLAN.md`](BUILD_PLAN.md), which covers Phase 0/1. This covers how real
information enters the ledger — dev guide Phase 2 and the front half of Phase 3.

---

## 0. The problem this solves

Phase 1 proves the ledger mechanism works against synthetic fixtures. It says nothing about where
real events come from. Sourcing is simultaneously the thing the product cannot exist without and
the single largest source of legal and reputational risk in the system — the dev guide ranks it
Risk 5, "Copyright and contract violations. Impact: legal and operational failure."

The instinct for a news aggregator is to start with news outlets. That instinct is wrong here, for
three separate reasons:

1. **Legally.** Most major publishers' terms prohibit automated collection outright. Wire services
   are licensed commercial products, not open feeds. Starting there means starting in violation.
2. **Architecturally.** The product's thesis is *events over articles*. An outlet's article is
   evidence *about* an event. A government agency's rule, a regulator's filing, or a seismograph
   reading **is** the event. Seeding from primary sources is not a compliance compromise — it is
   the purest possible expression of the data model.
3. **Practically.** Official sources publish structured, machine-readable, timestamped records with
   stable identifiers and their own correction mechanisms. They are the easiest possible input for
   proving the pipeline, and the hardest possible input to get legally wrong.

---

## 1. Three-tier source strategy

### Tier 0 — Official primary (the spine)

Public-domain or explicitly open-licensed institutional sources with documented APIs. No scraping,
no ToS ambiguity, no rate-limit guesswork.

Candidate seed set, all pending the §2 review gate:

| Source | Why it qualifies | What it yields |
|---|---|---|
| Federal Register API | US federal works are not subject to copyright (17 U.S.C. §105); documented public API | Rules, proposed rules, executive orders — high institutional consequence |
| SEC EDGAR | Public domain; documented submissions API and fair-access policy | Filings, 8-Ks — high economic consequence, precise timestamps |
| USGS earthquake feeds | Public domain; real-time GeoJSON built for programmatic use | Disasters — fast-moving events with genuine magnitude revisions |
| NWS / NOAA (`api.weather.gov`) | Public domain; documented API | Severe-weather alerts, with native update and cancellation semantics |
| GovInfo / Congress.gov | Public domain; documented APIs | Legislative actions |
| EUR-Lex, ECB, Eurostat | EU open-data terms | Non-US coverage, which matters for the geographic-concentration audit |
| WHO, UN, World Bank | Open data licences (World Bank data is CC BY 4.0) | Health, development, global institutional events |

**What Tier 0 proves:** the full ledger loop against reality — event creation, versioning, status
transitions, and genuine corrections. Agencies issue real corrections and withdrawals, which
exercises the correction and retraction paths with authentic data rather than invented scenarios.

**What Tier 0 cannot prove — and this is the important limitation:** deduplication, source
independence, contradiction detection, and cross-source confidence. A Federal Register rule has
exactly one authoritative source. The headline features of this system are invisible in Tier 0.
Anyone reviewing a Tier 0-only feed would be seeing the ledger work, not the product work.

### Tier 1 — Explicitly open publishers (corroboration)

Sources carrying an explicit licence permitting reuse. Candidates: Wikinews (CC BY 2.5), The
Conversation (CC BY-ND), ProPublica (documented republication terms plus an API), arXiv and PMC
metadata, institutional science press offices.

This tier exists specifically to supply **multiple independent outlets covering one development**,
which is what makes clustering, independence grouping, and contradiction detection observable at
all. Tier 1 is not optional garnish; without it the system's distinguishing claims go untested.

### Tier 2 — Conventional publisher feeds (breadth)

Public RSS/Atom from ordinary outlets. Metadata, fingerprints, and original summaries only — never
full text in the public repository (ADR-0013).

This is the highest-risk tier and is **deferred indefinitely**. It requires per-publisher terms
review, and for some publishers the honest answer will be "not without a licence." A defensible
long-term position may be that Tier 2 never happens without paid licensed access. Nothing about
Tiers 0 and 1 depends on resolving this.

---

## 2. The approval gate

`docs/SOURCES.md` already requires a `last_policy_review` timestamp on every registry entry and
states that adding a real source is a governance act. This is that act. **No source is activated
without every box checked and recorded:**

- [ ] `robots.txt` permits our declared user-agent on the specific paths used
- [ ] Terms of service read; `terms_url` recorded in the registry
- [ ] Licence identified by SPDX ID where one exists; "none stated" recorded explicitly, and treated
      as constraining rather than permitting
- [ ] Access is via the publisher's own offered feed or API — never scraped HTML
- [ ] Documented rate limit respected; conditional GET (ETag / `If-Modified-Since`) implemented
- [ ] Declared `User-Agent` carrying a contact URL
- [ ] Reviewer and review date written into `sources/registry.json`

The licence facts asserted in §1 are *candidates for verification*, not settled conclusions. Each
is confirmed at review time, against the source's current terms, and re-confirmed on a schedule.
Terms change without notice; a registry that records a tier but not when anyone last looked is a
registry quietly drifting out of compliance.

---

## 3. Staging — never zero-to-public

Dev guide §27.3 requires a private staging data repository, and §27.4 requires that development
services never push to the production public repository. The sequence:

| Stage | Sources | Target | Exit condition |
|---|---|---|---|
| **Local** | recorded fixtures | temp repo | Phase 1 gate — *done, pending audit* |
| **Dev** | one live Tier 0 source | throwaway private repo | 24h clean run, no duplicate raw records |
| **Staging** | full Tier 0 seed set | **private** git repo | 7 continuous days — the Phase 2 gate |
| **Production** | approved set | public repo | explicit owner decision, after quality review |

The public repository sees nothing until a human has read a staging feed and judged it correct.
The failure mode this prevents is the one that actually matters: publishing a wrong, confidently
scored, real-world claim under a project whose entire premise is auditable trustworthiness.

---

## 4. Selection, not supply

Volume is not the constraint. The Federal Register alone runs roughly 50–100 documents a day;
USGS publishes dozens of qualifying events daily. Ingesting everything produces a feed that is
technically correct and editorially worthless.

So importance ranking must **gate entry to the active feed, not merely order it**. A minimum
importance threshold governs whether a normalized document becomes a published event at all, tuned
to hold 25–100 active events per guide §29. That threshold is a published, versioned parameter, not
a hidden constant — a feed that silently drops developments is exactly the "opaque ranking state"
the README disavows.

---

## 5. Execution sequence

| Step | Work | Blocked by |
|---|---|---|
| **S1** | JSON-API connector alongside the existing RSS one — Tier 0 is mostly JSON. Offline-tested against recorded fixtures. | nothing — code only |
| **S2** | Private raw-document store: immutable, content-addressed, outside the public repo | nothing — code only |
| **S3** | Source review (§2) + registry entries for the Tier 0 seed set | **owner approval of the seed list** |
| **S4** | Dev run: one source, live, 24h | **owner approval of network egress to third parties** |
| **S5** | Full Tier 0 in staging, 7-day soak → Phase 2 gate | S4 |
| **S6** | Dedup + clustering against real data, labelled benchmark → Phase 3 gate | S5 |
| **S7** | Tier 1 sources — first real test of independence and contradiction | S6 |
| **S8** | Public publication | **owner decision** |

S1 and S2 need no approval and can proceed as soon as the Phase 1 audit is reconciled. Everything
from S3 involves either third-party servers or the public record, and is the owner's call.

---

## 6. Honest risks

**Tier 0 success will overstate readiness.** Government feeds are structured, pre-deduplicated, and
carry stable identifiers — they are the *easy* clustering case. The guide calls clustering "the core
technical risk" (§10), and Tier 0 will not stress it. Do not read a clean 7-day Tier 0 soak as
evidence that clustering works.

**The distinguishing features stay untested until Tier 1.** Dedup, independence, contradiction, and
confidence evolution are the reasons this product is interesting, and Tier 0 exercises none of them.

**Publisher reliability scoring remains the sharpest edge.** Publishing tier ratings and an
ownership graph for named real organizations is defamation-adjacent. Tiers 0 and 1 largely sidestep
it — official sources and openly licensed publishers are a much easier set to rate defensibly — but
Tier 2 walks straight into it.

**Rate limits and terms are per-source and change.** Every connector needs its own backoff, its own
conditional-GET behaviour, and a scheduled re-review. A single misconfigured loop against a
government API is both an outage and a compliance incident.

**Cold-start credibility.** A ledger showing three events reads as broken. The Tier 0 set must go
live together, not one source at a time, so the first public feed has plausible coverage.
