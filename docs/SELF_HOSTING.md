# Self-hosting

> **Status: specification.** This component is not implemented. See [STATUS.md](../STATUS.md).
>
> There is no `git-news-platform` repository, no Docker image, no `docker-compose.yml`, and no
> `.env.example`. The `docker compose up -d` sequence in the README will not work. The deployment
> described below is a design.
>
> What *does* run today is the Python platform in [`platform/`](../platform/), offline, against
> synthetic fixtures. That is covered in [§2](#2-what-actually-runs-today).

---

## 1. Why you might self-host

Three reasons, in decreasing order of how well the current design serves them.

**You want the data, not the service.** Then do not self-host. Clone the public repository. It is
the complete public record, it is verifiable against commit hashes, and it costs you a `git pull`.
Nothing in a self-hosted deployment gives you a better copy of public data.

**You want a private ledger over your own sources.** Internal incident feeds, a research corpus, a
regulated environment where nothing may leave the network. This is the case self-hosting is
designed for: the same pipeline, your sources, your Git remote, no public relay.

**You want to run the public pipeline yourself to audit it.** Reproducibility is a design goal — a
build from a given corpus at a given build time produces byte-identical output — so an independent
run is a meaningful check on the published one, provided you have the same inputs. The source
documents themselves are not distributed ([§6](#6-the-private-document-store)), so a full audit of
the public feed requires ingesting the same sources yourself.

---

## 2. What actually runs today

Offline, against fixtures, with no network access:

```bash
git clone https://github.com/fl-sean03/git-news.git
cd git-news

python3.12 -m venv .venv
.venv/bin/pip install -e "platform[dev]"

cd platform
../.venv/bin/python -m pytest -q
```

That exercises the parts that exist: identifiers, canonical serialization, schema validation, and
whatever else the test suite covers at the commit you cloned. It does not ingest anything, does not
reach the network, and does not publish a feed.

[STATUS.md](../STATUS.md) is the authoritative list of which components exist. This document is
about the target deployment; do not infer from its length that the stack is ready.

Development setup, including the layout of the platform subtree, is in
[CONTRIBUTING.md](../CONTRIBUTING.md).

---

## 3. Target architecture

```text
                 ┌──────────────┐
  public web ───►│  Ingestion   │  robots/ToS-constrained fetchers, per-host rate limits
                 └──────┬───────┘
                        ▼
                 ┌──────────────┐        ┌──────────────────┐
                 │ Normalize    │───────►│ Document store   │  raw text — PRIVATE, never published
                 └──────┬───────┘        └──────────────────┘
                        ▼
                 ┌──────────────┐
                 │ Dedup +      │  URL canonicalization, SimHash/MinHash, syndication detection
                 │ Cluster      │
                 └──────┬───────┘
                        ▼
                 ┌──────────────┐
                 │ Claims +     │  evidence edges, confirmation ruleset, status machine
                 │ Verify       │
                 └──────┬───────┘
                        ▼
                 ┌──────────────┐        ┌──────────────────┐
                 │ Event store  │───────►│ Publisher        │───► Git remote
                 │ (Postgres)   │        │ (deterministic)  │
                 └──────────────┘        └────────┬─────────┘
                                                  ├──► Webhook relay
                                                  ├──► SSE stream
                                                  └──► API
```

| Service | Responsibility | Required for a local-only deployment |
|---|---|---|
| PostgreSQL | Canonical event store, source registry, job state | yes |
| Redis | Queues, rate-limit counters, stream fan-out | yes |
| Object storage | Raw document store, archive artifacts | yes (a filesystem path is acceptable) |
| Ingestion workers | Fetch permitted source material | yes |
| Event pipeline | Normalize, dedup, cluster, extract, verify, rank | yes |
| Publisher | Generate artifacts, validate, commit, push | yes |
| Webhook relay | Signed push delivery | no |
| SSE stream | Continuous delivery | no |
| API | GraphQL query layer | no |

The last three exist only to serve consumers who are not cloning your repository. A local-only
deployment that publishes to a private Git remote does not need any of them, and leaving them out
removes the only network-listening surfaces in the system.

---

## 4. Deployment

```bash
git clone https://github.com/fl-sean03/git-news-platform.git
cd git-news-platform

cp .env.example .env
$EDITOR .env
docker compose up -d
```

> Neither the repository nor the images exist. This is the intended shape, recorded so the
> configuration surface is designed rather than accreted.

### 4.1 Configuration

| Variable | Meaning |
|---|---|
| `GITNEWS_DATABASE_URL` | PostgreSQL connection string |
| `GITNEWS_REDIS_URL` | Redis connection string |
| `GITNEWS_OBJECT_STORE` | S3-compatible URL or a filesystem path |
| `GITNEWS_LEDGER_REMOTE` | Git remote the publisher pushes to |
| `GITNEWS_LEDGER_BRANCH` | Branch to publish on. Default `main` |
| `GITNEWS_DATA_STATUS` | `fixture` or `live`. Stamped on every artifact |
| `GITNEWS_BATCH_INTERVAL` | Publication interval. Default `5m` |
| `GITNEWS_RULESET_VERSION` | Confirmation ruleset in force. `confirmation-v1` |
| `GITNEWS_SCHEMA_DIR` | Override for the public schema directory |
| `GITNEWS_USER_AGENT` | Identifies your crawler honestly. **You must set this** |
| `GITNEWS_CONTACT_URL` | Reachable contact for publishers. **You must set this** |
| `GITNEWS_MAX_RPS_PER_HOST` | Per-host fetch rate limit |
| `GITNEWS_RELAY_ENABLED` | Default `false` |
| `GITNEWS_API_ENABLED` | Default `false` |

Two of these are not optional in any deployment that fetches from the public web.
`GITNEWS_USER_AGENT` and `GITNEWS_CONTACT_URL` are how a publisher identifies and reaches whoever
is fetching from them. A crawler that will not say who it is has no business fetching.

### 4.2 Local-only mode

```bash
GITNEWS_LEDGER_REMOTE=/srv/git/my-ledger.git
GITNEWS_RELAY_ENABLED=false
GITNEWS_API_ENABLED=false
GITNEWS_DATA_STATUS=live
```

The publisher commits and pushes to a local or private remote. Consumers `git clone` it. No public
relay, no inbound network surface, and the full change history is preserved exactly as in the public
ledger — because it is the same publisher writing the same artifacts.

---

## 5. Bring your own sources

**The source registry ships empty.** There are no real publishers in it and no default source list
is provided. This is not an omission to be fixed at deployment time — it is a constraint you
inherit.

Before you ingest anything:

- Confirm that fetching is permitted under the publisher's robots directives, terms of service, and
  licence. A paywall or an anti-scraping measure is a refusal, not an obstacle.
- Set per-host rate limits you would be comfortable defending.
- Record `robots_policy`, `terms_url`, `license`, and `last_policy_review` on every registry
  entry, and a `quotation_limit` on every document. The publisher enforces the quotation limit; it
  cannot enforce a limit you did not record.
- Assign `reliability_tier` and `independence_group` from evidence. Every confirmation your
  deployment makes rests on these two fields being right.

Registry fields, tier criteria, and the independence model are in [SOURCES.md](SOURCES.md).

If your deployment publishes anywhere others can read, set `GITNEWS_DATA_STATUS` honestly. A
synthetic corpus published as `live` is the failure mode the field exists to prevent.

---

## 6. The private document store

Near-duplicate detection requires comparing the actual text of source documents. That text is
generally not yours to republish, so it never enters the Git ledger. It lives in the object store,
alongside the platform, and stays there.

| In the ledger (public) | In the object store (private) |
|---|---|
| `content_hash`, `span_hash` | Retrieved document text |
| Shingle and SimHash fingerprints | Token streams |
| `duplication_ratio` | Pairwise comparison matrices |
| Bounded quotes, within the publisher's limit | Everything beyond that limit |

Two operational consequences. **Back them up separately** — losing the ledger loses reproducible
public output; losing the document store loses the ability to re-derive independence judgements.
And **do not put the object store behind a public URL**, even an unlisted one. The boundary is a
licensing boundary, not an access-control preference
([ADR-0013](../governance/decisions/ADR-0013-fingerprints-public-text-private.md)).

---

## 7. Keeping builds deterministic

A self-hosted publisher inherits the same guarantee as the public one: same corpus, same code
version, same ruleset version, same build time produce byte-identical output. Four things break it,
all of them in your operational control:

- **Passing a wall-clock time as build time per artifact** instead of once per build. `build_time`
  is one input, fixed for the whole build.
- **Running two publishers against one remote.** The publisher assumes it is the only writer on the
  branch. Concurrent writers produce merge states nobody can reproduce.
- **Mixing schema versions.** Pin `GITNEWS_SCHEMA_DIR` to the schema directory matching your code
  version. A mismatch produces artifacts that validate locally and nowhere else.
- **Locale-dependent environments.** Run with a fixed `LC_ALL` and `TZ=UTC`. Sorting and formatting
  must not vary with the host.

Verify determinism after any upgrade by building the same corpus twice at the same build time and
diffing the outputs. If they differ, something in your deployment reads the clock or iterates a
set, and the diff will show you where.

---

## 8. Operational expectations

| | |
|---|---|
| Publication cadence | 5 minutes |
| Repository growth | Grows monotonically. Rotate to archives per the retention policy in the [README](../README.md) |
| Clone cost for consumers | Use `--filter=blob:none --depth=1`; the active window is small, history is not |
| Backups | Ledger remote **and** object store, separately |
| Upgrades | Schema changes are governance acts. Read [CONTRIBUTING.md](../CONTRIBUTING.md) before bumping `schema_version` |

A deployment that publishes to a public remote takes on the same obligations the public instance
has: honest `data_status`, honoured robots directives, enforced quotation limits, and corrections
that are recorded rather than overwritten. The software will not stop you from violating any of
these. [METHODOLOGY.md](METHODOLOGY.md) is the policy you are agreeing to operate.

---

## See also

- [CONTRIBUTING.md](../CONTRIBUTING.md) — development setup, tests, schema governance
- [SOURCES.md](SOURCES.md) — registry fields, tiers, licensing posture
- [METHODOLOGY.md](METHODOLOGY.md) — the rules the pipeline implements
- [SECURITY.md](../SECURITY.md) — threat model for an operator
- [STATUS.md](../STATUS.md) — what actually runs today
