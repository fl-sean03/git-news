# Subscribe

> **Status: specification.** This component is not implemented. See [STATUS.md](../STATUS.md).
>
> No subscription service exists. There is no relay, no token issuance, no `gitnews subscribe`
> command, and — because nothing is published yet — nothing to subscribe to. The mechanisms below
> are specified; none of them run.

---

## 1. Choosing a mechanism

Five ways to receive updates. They differ in who initiates, what infrastructure you depend on, and
whether you can verify what you received.

| Mechanism | Direction | Latency | Depends on | Verifiable | Filtering |
|---|---|---|---|---|---|
| **Git pull** | you poll | your interval | GitHub only | **yes** — commit hash | client-side, unlimited |
| **Raw HTTP** | you poll | your interval | GitHub only | partial — ETag | client-side, unlimited |
| **RSS / Atom** | you poll | your interval | GitHub only | no | one feed per topic |
| **Webhooks** | we push | seconds | the relay | yes — HMAC | server-side |
| **SSE** | we push | seconds | the stream service | no | server-side |

**Git pull is the recommended default and will remain so.** It has the fewest moving parts, the
strongest integrity guarantee, no rate limit, no token, and no dependency on any service this
project operates. Everything else is a convenience layered on top of the same data.

The push mechanisms exist because a five-minute poll on a repository you do not otherwise need is
wasteful, and because reactive systems want to be woken rather than to ask.

---

## 2. Git

The whole interface:

```bash
git clone --filter=blob:none --depth=1 https://github.com/fl-sean03/git-news.git
cd git-news
```

Then, on whatever interval suits you:

```bash
git pull --quiet
git diff HEAD@{1}..HEAD -- updates/
```

The manifest under `updates/` names every event that changed and how
([DATA_MODEL.md §9](DATA_MODEL.md#9-update-manifest)). A consumer that reads only the manifest can
reconstruct the full change set without diffing the event files — that is the property the
publication loop is built to guarantee.

Once the CLI exists:

```bash
gitnews diff --since 2h --importance 0.70
gitnews watch --topic technology --importance 0.80
```

Publication runs in five-minute batches, so polling faster than that gains nothing.

**Why this is the strongest option.** You receive a commit hash. Every object under it is
content-addressed. If a byte of history changed, your clone tells you. No other mechanism on this
page gives you that.

---

## 3. Raw HTTP

For clients that want the current feed and nothing else:

```bash
curl -L https://raw.githubusercontent.com/fl-sean03/git-news/main/latest.json
```

Send `If-None-Match` with the previous `ETag` and handle `304 Not Modified` — otherwise you are
downloading the entire active window every poll to learn that nothing changed.

`latest.jsonl` is the same content, one summary per line, for clients that process a record at a
time rather than parsing a whole document.

---

## 4. RSS / Atom

```text
feeds/global.xml
feeds/technology.xml
feeds/politics.xml
```

One entry per event, ordered identically to `latest.json`. Entries carry the event ID, status,
importance, and a link to the canonical event file.

Feed readers were built for documents, and an event that changes eight times is either eight
entries or one entry that silently mutates. GIT News emits **one entry per event**, updated in
place, with the version number in the entry ID so that a reader tracking IDs sees a new entry when
the version moves. This is a compromise; RSS has no good representation of a mutable record. If
change history matters to you, use Git.

WebSub hub discovery is advertised in each feed for readers that support push.

---

## 5. Webhooks

```bash
curl -X POST https://relay.git-news.local/v1/subscriptions \
  -H "Authorization: Bearer $GIT_NEWS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://example.com/hooks/news",
    "topics": ["technology", "science"],
    "minimum_importance": 0.80,
    "change_types": ["added", "confirmed", "corrected", "retracted"]
  }'
```

Payloads are signed with HMAC-SHA256 and retried with exponential backoff. Full specification —
payload shape, headers, signature verification, retry schedule, replay — in
[WEBHOOKS.md](WEBHOOKS.md).

Or, once the CLI exists:

```bash
gitnews subscribe \
  --topic technology \
  --importance 0.80 \
  --webhook https://example.com/hooks/news
```

---

## 6. Server-Sent Events

```bash
curl -N -H "Accept: text/event-stream" \
  "https://stream.git-news.local/v1/events?topic=technology&importance_gte=0.8"
```

Long-lived connection, one message per change, resumable with `Last-Event-ID`. Specification in
[STREAMING.md](STREAMING.md).

---

## 7. GitHub Actions

React to publication in your own workflow:

```yaml
name: React to GIT News

on:
  repository_dispatch:
    types: [git-news-update]

jobs:
  process:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Pull latest news
        run: |
          git clone --depth=2 https://github.com/fl-sean03/git-news.git news
          cd news
          git diff HEAD~1..HEAD -- updates/
```

Or a scheduled pull, which depends on nothing but GitHub:

```yaml
on:
  schedule:
    - cron: "*/15 * * * *"
```

---

## 8. Filters

The same filter vocabulary applies to webhooks, SSE, and the CLI. Filters are conjunctive: a change
is delivered when it matches **every** specified filter.

| Filter | Type | Matches when |
|---|---|---|
| `topics` | string[] | The event carries at least one of these tags |
| `locations` | string[] | The event's `locations[]` intersects this set (ISO codes) |
| `status` | enum[] | The event's status is in this set |
| `change_types` | enum[] | The change type is in this set |
| `minimum_importance` | score | `importance >= value` |
| `minimum_confidence` | score | `confidence >= value` |
| `entity_ids` | string[] | The event names one of these entities |
| `publisher_ids` | ULID[] | At least one source document is from one of these publishers |
| `languages` | string[] | The event's language is in this set |

Three behaviours worth knowing before you tune a filter.

**Filter on `importance`, not `rank_score`.** `importance` is time-independent and stored on the
event, so `minimum_importance: 0.80` means the same thing next month. `rank_score` decays with age
and exists only in ranking files; a threshold against it would quietly stop matching things as they
aged. See [RANKING.md §2](RANKING.md#2-two-scores-deliberately-separated).

**Corrections and retractions ignore your importance floor.** If you received an event, you are
told when it is corrected or withdrawn, even if its importance has since dropped below your
threshold. Silently withholding a retraction from someone who received the original claim would be
the worst possible failure of this system.

**`metadata_only` is never delivered.** It is recorded in the manifest and excluded from every
subscription. Waking a consumer for a non-substantive change is noise by definition.

**No filter can request more than the public feed contains.** There is no privileged subscription
tier, no early access, and no filter that exposes data absent from the repository.

---

## 9. Choosing a polling interval

| Interval | Reasonable for |
|---|---|
| 5 min | Matches the publication batch. Nothing is gained below this. |
| 15 min | Dashboards, alerting on high-importance events |
| 1 h | Digests, analytics, most agent workloads |
| 1 day | Archives, research corpora |

Polling faster than the batch interval costs you bandwidth and gains you nothing: there is no
partial state between batches. If you need lower latency than five minutes, use webhooks or SSE —
that is what they are for.

---

## 10. At-least-once, and what that means for you

Push delivery is **at-least-once**. A relay that crashes after sending and before recording the
send will resend. Consumers must be idempotent.

Deduplicate on `(event_id, version)`. Both are in every payload, `version` is monotonic per event,
and a redelivery carries an identical pair. Deduplicating on update ID alone is not sufficient —
one update legitimately touches many events.

If your consumer was offline, do not try to reconstruct what you missed from the push stream.
Replay it from the ledger, which is complete by construction:

```bash
git log --since="2 hours ago" --name-only -- updates/
```

---

## See also

- [WEBHOOKS.md](WEBHOOKS.md) — payload, signature, retry, replay
- [STREAMING.md](STREAMING.md) — SSE and resumption
- [API.md](API.md) — query interface
- [DATA_MODEL.md](DATA_MODEL.md) — what is in a change
- [STATUS.md](../STATUS.md) — what actually runs today
