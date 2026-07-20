# API

> **Status: specification.** This component is not implemented. See [STATUS.md](../STATUS.md).
>
> There is no API server, no endpoint, no token issuance, and no rate limiter. Every URL in this
> document is a placeholder. The GraphQL schema below is a design, not a deployment.

---

## 1. What to use instead, today and always

The repository is the primary interface. The API is a convenience layer over data that is already
public; it will never expose anything the repository does not.

```bash
# the whole active feed, no client, no token
curl -L https://raw.githubusercontent.com/fl-sean03/git-news/main/latest.json

# incremental sync
git pull --quiet
git diff HEAD@{1}..HEAD -- updates/
```

For most uses this is better than the API: no authentication, no rate limit, no availability
dependency, no version skew, and the integrity of what you received is verifiable against the
commit hash. An API is worth having for queries that would otherwise require cloning the whole
corpus — full-text search, entity lookup across archives, historical range queries — and not much
else.

> `latest.json` does not exist yet either. Nothing is published. See [STATUS.md](../STATUS.md).

---

## 2. Shape

| | |
|---|---|
| Protocol | GraphQL over HTTP `POST` |
| Endpoint | `https://api.git-news.local/v1/graphql` *(placeholder)* |
| Auth | `Authorization: Bearer <token>`; anonymous access permitted at a lower rate limit |
| Content type | `application/json` |
| Versioning | Path-versioned (`/v1`). Schema additions are non-breaking; removals bump the path |
| Introspection | Enabled |

GraphQL rather than REST because the event object is deeply nested and consumers want wildly
different depths of it. A feed reader wants fourteen summary fields; a verification tool wants
every claim, every evidence edge, and the publisher record behind each source. Under REST that is
either an over-fetch or a dozen round trips.

**Every response is derived from a specific commit.** Responses carry the commit they were built
from, so an API result and a `git checkout` of that commit agree exactly:

```text
X-GitNews-Commit: 8d6a3b2c80f72c6b1a4e...
X-GitNews-Schema-Version: 0.1.0
X-GitNews-Data-Status: fixture
```

---

## 3. Schema

```graphql
scalar Timestamp   # RFC 3339, UTC, second precision: 2026-07-19T18:40:03Z
scalar Score       # number in [0,1], at most 3 decimal places
scalar ID26        # prefixed ULID: evt_01K0A2Z6RMTH7N4J9W8G5A2M1P

enum EventStatus  { SIGNAL DEVELOPING CONFIRMED DISPUTED RESOLVED RETRACTED DISMISSED }
enum ClaimStatus  { PROPOSED CORROBORATED VERIFIED DISPUTED REFUTED RETRACTED }
enum Stance       { SUPPORTS CONTRADICTS }
enum DataStatus   { LIVE FIXTURE }
enum Topic        { TECHNOLOGY SCIENCE BUSINESS POLITICS WORLD SECURITY HEALTH CLIMATE }
enum ChangeType   {
  ADDED MODIFIED CONFIRMED CORRECTED SUPERSEDED
  MERGED SPLIT RETRACTED RANK_CHANGED METADATA_ONLY
}
enum ClaimType {
  OCCURRENCE QUANTITY DATE LOCATION ATTRIBUTION CAUSATION
  POLICY_CHANGE LEGAL_STATUS FINANCIAL_RESULT ORGANIZATIONAL_ACTION
}
enum SourceType {
  OFFICIAL_PRIMARY DIRECT_EVIDENCE PRIMARY_REPORTING EXPERT_ANALYSIS
  SECONDARY_REPORTING AGGREGATION PRESS_RELEASE SOCIAL_ATTRIBUTABLE
}
enum CorrectionType  { FACTUAL ATTRIBUTION QUANTITY DATE SCOPE RETRACTION }
enum ReliabilityTier { A B C D }
enum EntityType      { COUNTRY ORGANIZATION PERSON PLACE PRODUCT OTHER }
enum RankingProfile  {
  GLOBAL TECHNOLOGY SCIENCE BUSINESS POLITICS WORLD SECURITY HEALTH CLIMATE
}

type Event {
  id: ID26!
  version: Int!
  slug: String
  headline: String!
  summary: String!
  status: EventStatus!
  language: String

  firstSeen: Timestamp!
  lastUpdated: Timestamp!
  publishedAt: Timestamp

  importance: Score!
  confidence: Score!
  rankingHints: RankingHints        # the feature vector; partial by design

  topics: [Topic!]!
  locations: [String!]!
  entities: [Entity!]!

  claims: [Claim!]!
  sources: [SourceDocument!]!

  independentSourceCount: Int!
  lastChangeType: ChangeType
  supersedes: Event
  supersededBy: Event
  mergedFrom: [Event!]!
  splitInto: [Event!]!
  resolutionNote: String

  corrections: [Correction!]!
  provenance: Provenance!
  path: String!          # repository-relative path to the canonical file
  dataStatus: DataStatus!
}

type Claim {
  id: ID26!
  text: String!
  claimType: ClaimType!
  status: ClaimStatus!
  confidence: Score!
  core: Boolean!
  humanReviewed: Boolean!
  firstSeen: Timestamp!
  lastEvaluated: Timestamp!
  rulesetVersion: String!
  extractorVersion: String!
  evidence: [Evidence!]!
}

"""The eleven ranking features plus duplicationRatio. Every field is nullable:
a feature the extractor could not determine is absent, not zero."""
type RankingHints {
  affectedPopulation: Score
  economicConsequence: Score
  institutionalConsequence: Score
  securityConsequence: Score
  policySignificance: Score
  geographicScope: Score
  irreversibility: Score
  escalationPotential: Score
  scientificSignificance: Score
  novelty: Score
  persistence: Score
  duplicationRatio: Score
}

type Evidence {
  source: SourceDocument!
  stance: Stance!
  quote: String          # absent where licensing forbids quotation
  spanHash: String
}

type SourceDocument {
  id: ID26!
  publisherId: ID26!
  publisherName: String!        # denormalized, so an event reads standalone
  reliabilityTier: ReliabilityTier!
  publisher: Publisher!         # resolved from the registry
  url: String!
  title: String!
  author: String
  publishedAt: Timestamp!
  retrievedAt: Timestamp!
  sourceType: SourceType!
  independenceGroup: String!
  language: String!
  contentHash: String!
}

type Publisher {
  id: ID26!
  name: String!
  homepage: String!
  country: String!
  reliabilityTier: ReliabilityTier!
  independenceGroup: String!
  ownershipGroup: String!
  accessMethod: String!
  lastPolicyReview: Timestamp!
  termsUrl: String
  license: String
}

type Entity { id: String!  name: String!  type: EntityType! }

type Provenance {
  codeVersion: String!
  schemaVersion: String!
  rulesetVersion: String!
  buildId: ID26!
  model: String            # absent means no model contributed
  promptVersion: String
}

type RankedEvent {
  rank: Int!
  event: Event!
  headline: String!
  importance: Score!
  confidence: Score!
  freshness: Score!                 # ranking-only; not stored on the event
  rankScore: Score!
  components: [Contribution!]!      # 13 entries: 11 features + 2 penalties
  path: String!
}

type Contribution { feature: String!  value: Float! }   # may be negative

type Ranking {
  profile: RankingProfile!
  generatedAt: Timestamp!
  buildId: ID26!
  weights: [Weight!]!               # the profile's full published weight table
  entries: [RankedEvent!]!
}

type Weight { feature: String!  weight: Score! }

type Update {
  id: ID26!
  buildId: ID26!
  publishedAt: Timestamp!
  baseCommit: String!
  commit: String!
  counts: [ChangeCount!]!           # all 11 buckets, including zeros
  changes: [Change!]!
  manifestPath: String!
}

type ChangeCount { changeType: ChangeType!  count: Int! }
type Change      { event: Event!  changeType: ChangeType!  version: Int! }

type Correction {
  id: ID26!
  event: Event!
  claimId: ID26                     # absent for event-level corrections
  correctionType: CorrectionType!
  previousValue: String!
  correctedValue: String!
  reason: String!
  evidenceUrls: [String!]!          # at least one, always
  publishedAt: Timestamp!
}

input EventFilter {
  topics: [Topic!]
  locations: [String!]
  status: [EventStatus!]
  minimumImportance: Score
  minimumConfidence: Score
  updatedSince: Timestamp
  updatedUntil: Timestamp
  entityId: String
  publisherId: ID26
  query: String          # full-text over headline and summary
}

enum EventOrder { RANK_SCORE_DESC LAST_UPDATED_DESC FIRST_SEEN_DESC IMPORTANCE_DESC ID_ASC }

type EventConnection {
  edges: [EventEdge!]!
  pageInfo: PageInfo!
  totalCount: Int!
}
type EventEdge { cursor: String!  node: Event! }
type PageInfo  { hasNextPage: Boolean!  endCursor: String! }

type Query {
  latest(first: Int = 50, after: String): EventConnection!
  event(id: ID26!): Event
  eventBySlug(slug: String!): Event
  events(filter: EventFilter, order: EventOrder = RANK_SCORE_DESC,
         first: Int = 50, after: String): EventConnection!

  ranking(profile: RankingProfile! = GLOBAL, first: Int = 50): Ranking!
  updates(since: Timestamp, sinceUpdateId: ID26, first: Int = 50, after: String): [Update!]!
  update(id: ID26!): Update
  corrections(since: Timestamp, first: Int = 50, after: String): [Correction!]!
  publishers(tier: ReliabilityTier): [Publisher!]!

  buildInfo: BuildInfo!
}

type BuildInfo {
  commit: String!
  publishedAt: Timestamp!
  schemaVersion: String!
  rulesetVersion: String!
  dataStatus: DataStatus!
  windowRecentHours: Int!           # published policy: 72
  windowExtendedDays: Int!          # published policy: 14
  windowExtendedStatuses: [EventStatus!]!
}
```

There is no `Mutation` type. The API is read-only. Corrections and source proposals go through
review, not through an endpoint — see [CONTRIBUTING.md](../CONTRIBUTING.md).

---

## 4. Examples

**The top of the feed, summary depth.**

```graphql
query {
  latest(first: 10) {
    edges { node { id headline status importance confidence lastUpdated path } }
  }
}
```

**One event, full evidence depth.**

```graphql
query {
  event(id: "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P") {
    headline status confidence independentSourceCount
    claims {
      text claimType status confidence core humanReviewed rulesetVersion
      evidence {
        stance spanHash quote
        source { url publishedAt sourceType publisherName reliabilityTier independenceGroup }
      }
    }
  }
}
```

**What changed since a known update.**

```graphql
query {
  updates(sinceUpdateId: "upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W", first: 20) {
    id publishedAt commit
    counts { changeType count }
    changes { changeType event { id headline importance } }
  }
}
```

`sinceUpdateId` is the resumption primitive: ULIDs are monotonic, so "everything after this one" is
exact and needs no clock agreement between client and server. It is the same identifier the SSE
stream uses as its event ID — see [STREAMING.md](STREAMING.md).

---

## 5. Pagination

Cursor-based. Cursors are opaque strings encoding the sort key and the record ULID, so a page
boundary is stable even if scores change between requests. Offset pagination is not offered: with a
feed that reorders continuously it silently skips and duplicates records.

```graphql
{ latest(first: 50, after: "eyJyIjowLjU4NCwiaWQiOiJldnRfMDFLMEEyWjZSTVRIN04ifQ") { ... } }
```

Maximum `first` is 200. Requests above it are clamped, not rejected.

---

## 6. Errors

Standard GraphQL `errors[]`, with a machine-readable code:

| Code | HTTP | Meaning |
|---|---|---|
| `NOT_FOUND` | 200 | The identifier does not exist. `data` field is null; not an HTTP error. |
| `INVALID_ID` | 200 | Malformed identifier — see the regex in [DATA_MODEL.md §3](DATA_MODEL.md#3-identity). |
| `INVALID_CURSOR` | 200 | Cursor is unparseable or from an incompatible schema version. |
| `QUERY_TOO_COMPLEX` | 200 | Exceeds the depth or cost budget. |
| `UNAUTHENTICATED` | 401 | Token missing or invalid. |
| `RATE_LIMITED` | 429 | See [§7](#7-rate-limits). `Retry-After` is set. |
| `INTERNAL` | 500 | Server fault. Carries a request ID; report it. |

A query for a retracted event returns the event with `status: RETRACTED`. It does not return
`NOT_FOUND`. Retracted records remain readable — that is the point of retraction being a state
rather than a deletion.

---

## 7. Rate limits

| Tier | Requests / minute | Query cost / minute |
|---|---:|---:|
| Anonymous | 60 | 6 000 |
| Authenticated | 600 | 120 000 |

Cost is charged per resolved node, so a shallow query over many events and a deep query over one
are priced comparably. Limits are reported on every response:

```text
X-RateLimit-Limit: 600
X-RateLimit-Remaining: 574
X-RateLimit-Reset: 1784654400
```

A consumer that regularly hits these limits is using the wrong interface. Mirror the repository —
see [SUBSCRIBE.md](SUBSCRIBE.md).

---

## 8. Guarantees, and what is deliberately absent

**Guaranteed.**

- Every response is derived from a published commit and reports which one.
- Field semantics match [DATA_MODEL.md](DATA_MODEL.md) exactly; the API introduces no field that
  does not exist in the repository.
- Scores are the published, quantized values. The API never recomputes them at request time.
- Retracted and corrected records stay readable.

**Deliberately absent.**

- **No writes.** Nothing published can be changed through the API.
- **No private data.** Source document text and raw fingerprint inputs are not exposed here, or
  anywhere — see [SOURCES.md §7](SOURCES.md#7-fingerprints-are-public-text-is-not).
- **No personalization.** The same query with the same cursor returns the same result for every
  caller. There is no per-token ranking, and no request state influences ordering.
- **No undisclosed ranking.** Every ordering the API can produce is reproducible offline from the
  repository using the published weights in [RANKING.md](RANKING.md).

---

## See also

- [SUBSCRIBE.md](SUBSCRIBE.md) — every delivery mechanism, compared
- [WEBHOOKS.md](WEBHOOKS.md) — push delivery and signature verification
- [STREAMING.md](STREAMING.md) — SSE
- [DATA_MODEL.md](DATA_MODEL.md) — the objects behind every type above
- [STATUS.md](../STATUS.md) — what actually runs today
