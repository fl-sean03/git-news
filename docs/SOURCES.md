# Sources

Which publishers the ledger draws on, how they are classified, how independence is determined, and
what the repository may and may not republish.

> **Status: no real sources.** The source registry contains **zero** real publishers. Nothing has
> been ingested from the live web. The only entries that exist anywhere in this repository are
> invented publishers in an invented world, used to test the pipeline offline
> ([§9](#9-the-fixture-registry)). Adding a real source is a governance act that has not been
> performed. See [STATUS.md](../STATUS.md).

---

## 1. Publisher and document are different things

*A publisher* is an organization. *A source document* is one article, bulletin, filing, or dataset
it published at a specific time. Reliability, ownership, and independence belong to the publisher
and change on the timescale of years. URL, publication time, author, and classification belong to
the document and are fixed the moment it is captured.

Keeping them apart is not fastidiousness. If reliability lived on the document, revising one
publisher's tier would rewrite every event that publisher ever touched — thousands of files
changing to record one governance decision, and every one of those events appearing `modified` in a
diff that is supposed to describe changes in the world.
([ADR-0009](../governance/decisions/ADR-0009-publisher-vs-source-document.md).)

Document fields are in [DATA_MODEL.md §8](DATA_MODEL.md#8-publisher-vs-sourcedocument).
Publisher fields are below.

---

## 2. Registry fields

One record per publisher in `sources/registry.json`, sorted by `id` ascending. The shape is fixed
by [`source-registry.schema.json`](../schema/source-registry.schema.json).

| Field | Type | Req. | Meaning |
|---|---|---|---|
| `id` | `pub_` ULID | yes | Permanent identity. Referenced by every source document. |
| `name` | string | yes | Display name, used for attribution. |
| `homepage` | URL | yes | Canonical home page. |
| `country` | ISO 3166-1 alpha-2 | yes | Alpha-2 only — a publisher is registered in a country, not a subdivision. |
| `reliability_tier` | `A`–`D` | yes | Decides what can reach `verified`. See [§4](#4-reliability-tiers). |
| `independence_group` | slug | yes | The corroboration unit. Publishers sharing this value count once toward `independent_source_count`, however many of them file. See [§5](#5-independence-groups). |
| `ownership_group` | slug | yes | Who owns this outlet. Distinct from `independence_group`: common ownership implies non-independence, but non-independence also arises from syndication and shared reporting. |
| `access_method` | enum | yes | `rss`, `atom`, `json_feed`, `api`, `sitemap`, `html`. |
| `last_policy_review` | timestamp | yes | When a human last checked this publisher's terms, robots directives, and licence. Required and public — an unreviewed source is a liability, and a stale review should be visible rather than assumed current. |
| `terms_url` | URL | no | Terms governing access. Optional because many publishers have no discoverable terms page, and a fabricated URL is worse than an absent field. |
| `license` | string | no | SPDX identifier where one applies, otherwise a short policy label. Absence means "no stated licence", which constrains redistribution rather than permitting it. |
| `robots_policy` | URL | no | The `robots.txt` this publisher's access is evaluated against. The per-document evaluation result is recorded separately on each source document as `robots_state`. |

Two design points are worth reading twice.

**`ownership_group` and `independence_group` are separate fields.** Common ownership implies
non-independence, but the reverse does not hold: two independently owned outlets running the same
wire copy are not independent either. Collapsing the two fields would make the registry unable to
express the most common real case.

**`last_policy_review` is required.** Terms of service and robots directives change without notice.
A registry that records a tier but not when anyone last checked the licence is a registry that
quietly drifts out of compliance, and the drift is invisible.

Two companion files keep the registry itself stable:

- `sources/reliability.json` — tier history per publisher, so a tier change is a small append
  rather than a mutation of the main registry;
- `sources/ownership.json` — the ownership and syndication graph independence groups derive from.

Every registry change is a commit, reviewable in history like any other change to the ledger.

> These three files do not exist yet. The registry is empty because no source has been approved.

---

## 3. Classifying a document

Schema 0.1.0 does **not** carry a publisher-level class field. Classification happens per document,
through `source_type`, which is the honest place for it: a wire service can publish an official
transcript one hour and speculative analysis the next, and a class on the publisher would describe
neither accurately.

| `source_type` | Meaning |
|---|---|
| `official_primary` | Issued by the institution the news is about — a regulation text, an agency bulletin, an official transcript. |
| `direct_evidence` | Non-narrative primary material — sensor readings, imagery, filings, datasets. |
| `primary_reporting` | Original reporting based on the publisher's own sourcing. |
| `expert_analysis` | Domain-expert interpretation of facts reported elsewhere. |
| `secondary_reporting` | Reporting derived from other outlets' work. |
| `aggregation` | Republished or collected content with no original reporting. |
| `press_release` | Promotional or announcement material issued by an interested party. |
| `social_attributable` | A social post attributable to an identified account, where attribution is verifiable. |

Only `official_primary` and `direct_evidence` carry special weight in confirmation ruleset v1.
`press_release` and `social_attributable` exist so that material of those kinds is labelled as such
rather than laundered into `primary_reporting` — an announcement by an interested party is evidence
of the announcement, not of its content.

Full definitions are in [DATA_MODEL.md §12.4](DATA_MODEL.md#124-source-type).

---

## 4. Reliability tiers

| Tier | Meaning | Weight in confirmation |
|---|---|---|
| `A` | Institutional-grade accuracy record, published corrections policy, verifiable editorial accountability, identifiable responsible individuals. | Satisfies R1 with an `official_primary` document; counts toward R2 and R3. |
| `B` | Established outlet with a sound record. Corrections are handled, if less formally. | Counts toward R2 and R3. |
| `C` | Usable with corroboration. Uneven record, thin accountability, or a strong declared interest in the subject. | Never satisfies a rule. Its documents appear in the record and are visible. |
| `D` | Aggregators and low-accountability sources. | Signal only. Never counts toward confirmation. |

Tier is assigned from evidence:

- documented corrections policy and observed use of it;
- identifiable editorial accountability;
- observed accuracy on claims that were later independently settled;
- separation between reporting and ownership interests;
- whether the publisher distinguishes reporting from opinion.

Tier is **not** assigned by reach, political alignment, or agreement with other sources in the
registry. A high-tier source that reports something no one else does is exactly the case the tier
system exists to handle, and downgrading it for that would defeat the purpose.

Tiers are reviewed on a documented schedule — `last_policy_review` records when the check last
happened — and any change appends to `sources/reliability.json` with a reason. Retroactive rescoring of
already-published events is not performed — each event records the `ruleset_version` it was judged
under, so a consumer can always tell which rules applied.

How tiers enter confirmation is in [METHODOLOGY.md §4](METHODOLOGY.md#4-confirmation-ruleset-v1).

---

## 5. Independence groups

An independence group is a set of publishers that **do not corroborate each other**. Two documents
from the same group count once, no matter how many mastheads carried them.

`independence_group` is stored **on the document**, not only on the publisher. The publisher's
registry entry supplies the *default*; syndication detection may override it for a particular
document. Storing it per document preserves the historical judgement even if the registry is later
revised — and, more importantly, it is the only representation that can be correct.

Independence is a property of a **report**, not of a masthead. When Continental News Syndicate
republishes a Meridian Wire Service story, that specific document is not independent of the wire
story, even though Continental News Syndicate is ordinarily its own independence group. A model
that could only express publisher-level independence would count that republication as a second
confirmation, which is precisely the error the whole mechanism exists to prevent.

The two genuinely publisher-level fields on a document — `publisher_name` and `reliability_tier` —
are denormalized copies, and the publisher reconciles them against the registry at build time; a
disagreement fails the build rather than publishing a number derived from two sources of truth.
See [ADR-0016](../governance/decisions/ADR-0016-registry-reconciliation-and-document-level-independence.md).

Groups are derived from:

| Signal | Source | Evaluated |
|---|---|---|
| Common ownership (`ownership_group`) | registry | registry |
| Syndication relationship | `ownership.json` | registry |
| Known content-sharing agreement | `ownership.json` | registry |
| Shared reporting chain (one reporter, one pool) | `ownership.json` | registry |
| Direct citation of another source | document text | per batch |
| Common press release | document text | per batch |
| Near-duplicate language | text fingerprints | per batch |

Registry signals are governance decisions with a review trail. Per-batch signals are computed
deterministically from the documents in hand — the same documents always produce the same grouping.

**Grouping is directional in time.** If B publishes 40 minutes after A with near-identical text, B
is treated as derived from A. Where publication times are equal or unreliable, both collapse into a
single group and neither is credited as the original — an ordering the system cannot establish must
not become an independence claim it cannot support.

`independent_source_count` on an event is the number of distinct groups supporting at least one
claim ([DATA_MODEL.md §13](DATA_MODEL.md#13-derived-fields)). Ten syndicated copies of one wire
report yield 1.

---

## 6. Access, terms, and licensing

Source access must comply with applicable licences, contracts, platform terms, robots directives,
and law. This is a hard constraint on ingestion, not a policy statement appended after the fact.

**Retrieval.**

- `robots.txt` is honoured. `robots_policy: respected` is the default and is the only value
  permitted for a source ingested without a direct agreement.
- `explicit_permission` requires a recorded agreement with the publisher; `terms_url` must point at
  it or at the terms it was granted under.
- `not_applicable` is for material with no robots regime — a bulk dataset download, an official
  API with its own terms.
- Requests are rate-limited per host, identify themselves honestly in the user agent, and are not
  routed to disguise their origin.
- A paywall, a login wall, or an anti-scraping measure is a refusal. It is not an obstacle to route
  around.

**Republication.** The repository stores factual event descriptions, structured metadata, source
attribution, and **original** summaries. It does not republish full articles. Per source document,
the published record may include: publisher, author, title, canonical URL, publication time,
classification, limited quotation where legally permitted, claim-support relationships, and content
fingerprints.

**Quotation.** Every source document carries a `quotation_limit`: the maximum characters of it
permitted in an evidence quote, where `0` means no quotation at all. The schema caps any quote at
300 characters regardless; whichever limit is lower wins. An evidence edge that cannot quote within
the limit omits `quote` and keeps only its `span_hash` — verification survives, republication does
not.

A document also carries `redistribution` — `none`, `metadata_only`, `quote_limited`, or
`full_text` — recording what the licence actually permits, and `robots_state` — `allowed`,
`disallowed`, `unknown` — recording whether retrieval was.

**Attribution.** Publisher name and canonical URL travel with every record derived from a
document — `publisher_name` is denormalized onto the embedded source for exactly this reason.
Source-link preservation is a condition of reuse of GIT News data under
[CC BY-NC 4.0](../LICENSE-DATA); see [`LICENSE`](../LICENSE) for the split between the Apache-2.0
code and schemas and the non-commercially licensed published data.

A publisher's own `license` field constrains this further, and independently. Where a source
declares terms stricter than the repository's, the stricter terms govern what may be derived from
its documents, and absence of a declared licence means "no stated licence" — which restricts
redistribution rather than permitting it.

**Removal.** A publisher may ask to be removed from the registry. Its `status` becomes `retired`,
no further documents are ingested, and existing evidence edges remain — deleting them would
retroactively destroy the basis on which past events were confirmed. What was published stays
inspectable; what is collected stops.

---

## 7. Fingerprints are public, text is not

Independence detection requires comparing the actual language of two documents. Near-identical
wording is the strongest available syndication signal, and there is no substitute for it. But the
repository is not licensed to republish that text, and publishing it would be exactly the
full-article republication the content policy forbids.

The resolution ([ADR-0013](../governance/decisions/ADR-0013-fingerprints-public-text-private.md)):

| Public — in the repository | Private — in the platform's document store |
|---|---|
| `content_hash` — SHA-256 of the retrieved document | The retrieved document text |
| `normalized_text_hash` — the near-duplicate fingerprint | The normalized text it was computed from |
| `span_hash` — truncated digest of an evidence span | The span text |
| Shingle and SimHash fingerprints | The token stream they were built from |
| `duplication_ratio` — the derived measure | The pairwise comparison matrix |
| Bounded `quote`, within `quotation_limit` | Everything beyond that limit |

A fingerprint verifies a document you already hold. It does not reconstruct one you do not. That
asymmetry is what lets the independence claim be auditable without the repository becoming a mirror
of the sources it reads.

The private store is not part of this repository and is not distributed with it. A self-hoster runs
their own — see [SELF_HOSTING.md](SELF_HOSTING.md).

---

## 8. Proposing a source

Adding a real source is a governance act with a public review period. It has not been performed for
any publisher.

Open an issue using the source-proposal template with:

1. **Publisher name and homepage.**
2. **The `source_type` its documents will typically carry**, and why.
3. **Proposed `reliability_tier`** and the evidence for it — corrections policy, editorial
   accountability, observed accuracy. Assertions without evidence are not a basis for a tier.
4. **Proposed `independence_group`** and any ownership, syndication, or content-sharing
   relationships with publishers already in the registry.
5. **Access method** and the feed or API endpoints.
6. **Terms, robots posture, and licence** — a link to the governing terms, and a statement of
   whether ingestion is permitted under them.
7. **Declared interests** — your relationship to the publisher, if any.

The eventual CLI form:

```bash
gitnews source propose \
  --name "Valdenian Geological Institute" \
  --url "https://vgi.example/bulletins" \
  --type official_primary
```

> This command does not exist yet. See [STATUS.md](../STATUS.md).

A proposal is reviewed for: whether ingestion is permitted, whether the tier is supported by
evidence, and whether the independence grouping is right. Proposals that would add a source with an
undeclared relationship to an existing high-tier source are rejected until the relationship is
recorded, because that is precisely the failure mode independence groups exist to prevent.

**A publisher cannot buy a tier, a group, or inclusion.** See [FUNDING.md](../FUNDING.md).

---

## 9. The fixture registry

The pipeline is tested offline against an invented world. These are the only publishers that appear
anywhere in this repository, and they exist to exercise every branch of the tier and independence
logic without any real organization being described.

| Publisher | Tier | Country | Typical `source_type` |
|---|---|---|---|
| Valdenia Public Broadcasting | A | XA — Valdenia | `primary_reporting` |
| Meridian Wire Service | A | XB — Meridia | `official_primary`, `primary_reporting` |
| The Kestrel Chronicle | B | XC — Kestrel Islands | `primary_reporting` |
| Continental News Syndicate | B | XB — Meridia | `secondary_reporting` |
| Trade Signal Weekly | C | XA — Valdenia | `expert_analysis` |
| Openwire Aggregator | D | XC — Kestrel Islands | `aggregation` |

Organizations that appear as event subjects: Valdenian Geological Institute, Meridian Ministry of
Trade, Aurelian Dynamics, Northwind Semiconductor, Calder Freight Group, Kestrel Port Authority.

Three safety rules make this data unmistakable for real news:

- Country codes are ISO 3166-1 **user-assigned** codes — `XA`, `XB`, `XC` — which are permanently
  unallocated and can never collide with a real country.
- Every URL uses an RFC 2606 reserved domain: `https://vpb.example/…`, `https://mws.example/…`.
  These cannot resolve.
- Every generated artifact carries `"data_status": "fixture"`, and every generated Markdown file
  opens with a synthetic-data banner.

No real country, company, agency, publisher, or person appears in any fixture. Contributions must
follow the same rules — see [CONTRIBUTING.md](../CONTRIBUTING.md).

---

## See also

- [DATA_MODEL.md](DATA_MODEL.md) — source document and publisher fields
- [METHODOLOGY.md](METHODOLOGY.md) — how tiers and independence enter confirmation
- [RANKING.md](RANKING.md) — the duplication penalty
- [CONTRIBUTING.md](../CONTRIBUTING.md) — proposal procedure and fixture rules
- [STATUS.md](../STATUS.md) — what actually runs today
