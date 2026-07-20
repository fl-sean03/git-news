# Webhooks

> **Status: specification.** This component is not implemented. See [STATUS.md](../STATUS.md).
>
> No relay service exists. `relay.git-news.local` is a placeholder and does not resolve. No
> subscription can be created, no secret can be issued, and no delivery has ever been attempted.
> The specification below is a design.

---

## 1. What a webhook delivers

**A notification, not a data transfer.** The payload says what changed and where the manifest is.
It does not carry the events.

That is deliberate. A webhook body is the least trustworthy path the data takes — replayable,
spoofable before signature verification, and delivered out of order. So the repository stays the
source of truth and the payload is a pointer into it. A subscriber that acts on the body alone is
holding it wrong; one that fetches `manifest_url` gets the same bytes everyone else got.

Default delivery is **one POST per publication batch**, not one per event: a batch that changes
forty events would otherwise mean forty simultaneous requests to one endpoint, which is a denial of
service dressed as a feature. Narrow subscriptions may opt into per-event delivery, where the
payload additionally carries `event_id` and `event_version` — see [§3.1](#31-per-event-delivery).

---

## 2. Creating a subscription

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

Response:

```json
{
  "id": "sub_01K0A2Z6RMTH7N4J9W8G5A2T1Z",
  "url": "https://example.com/hooks/news",
  "secret": "whsec_...",
  "created_at": "2026-07-19T19:00:00Z",
  "status": "pending_verification"
}
```

The `secret` is returned **once**. It cannot be retrieved again; it can only be rotated.

Filter vocabulary is shared with SSE and the CLI — see
[SUBSCRIBE.md §8](SUBSCRIBE.md#8-filters).

### 2.1 Endpoint verification

Before any delivery, the relay sends a `webhook.verify` payload with a `challenge`. Echo it back in
the response body within 5 seconds to activate the subscription. This exists so that a subscription
cannot be used to point traffic at a third party's endpoint.

---

## 3. Payload

```json
{
  "schema_version": "0.1.0",
  "data_status": "fixture",
  "id": "upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W",
  "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2R1X",
  "published_at": "2026-07-19T19:00:00Z",
  "commit": "8d6a3b2c80f72c6b",
  "events": {
    "added": 14,
    "modified": 9,
    "corrected": 1,
    "retracted": 1
  },
  "topics": ["technology", "politics", "world"],
  "manifest_url": "/updates/2026/07/19/1840.jsonl",
  "signature_alg": "hmac-sha256",
  "retry_count": 0
}
```

| Field | Req. | Meaning |
|---|---|---|
| `id` | yes | Update ULID. Monotonic. The resumption key for replay. |
| `build_id` | yes | The build that produced the batch. |
| `published_at` | yes | When the batch published. |
| `commit` | yes | The commit this batch produced. Everything referenced is verifiable against it. |
| `events` | yes | Counts by change type, **non-zero buckets only**. An absent key means zero. |
| `topics` | yes | Topics touched by the batch. |
| `manifest_url` | yes | Where to fetch the full manifest. Repository-relative, or absolute for a self-hosted relay publishing from a private repository. |
| `signature_alg` | yes | `"hmac-sha256"`. Constant. |
| `retry_count` | yes | `0` on first delivery, incrementing per retry. |
| `event_id` | no | Present only on per-event deliveries. |
| `event_version` | no | Meaningful only alongside `event_id`. |

Three of these are load-bearing and easy to skim past.

**`signature_alg` is inside the signed body**, and it is a constant rather than an enum.
Negotiating algorithm agility in an unauthenticated field is a downgrade attack; adding an
algorithm is a schema version bump and a deliberate governance act.

**`retry_count` is signed**, so a subscriber can tell a genuine retry from a replayed first attempt,
and can distinguish "the relay is struggling" from "this is new".

**`events` is sparse here** and dense in the on-disk manifest. The manifest carries every bucket
even at zero, because a shape that depends on content turns a value change into a line insertion in
a diff. A webhook body is not diffed, so the argument does not apply and the payload stays small.

### 3.1 Per-event delivery

Where a subscription is narrow enough that fanning out one delivery per event is cheaper for the
subscriber than one batch it has to filter, the payload additionally carries `event_id` and
`event_version`. Those two fields are the idempotency key — deliveries are at-least-once, so
deduplication is the subscriber's problem and this is what it needs to solve it.

To fetch a full record, resolve its path against the repository:

```text
https://raw.githubusercontent.com/fl-sean03/git-news/<commit>/<path>
```

Pin the `<commit>` from the payload rather than using `main`. It makes the fetch reproducible and
immune to a batch landing between your delivery and your fetch. Event paths are partitioned by
`first_seen` and never move, so a path resolved once stays valid.

---

## 4. Headers

```text
POST /hooks/news HTTP/1.1
Content-Type: application/json
User-Agent: GitNews-Relay/1.0
X-GitNews-Delivery: dlv_01K0A2Z6RMTH7N4J9W8G5A2U2A
X-GitNews-Update-Id: upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W
X-GitNews-Subscription-Id: sub_01K0A2Z6RMTH7N4J9W8G5A2T1Z
X-GitNews-Commit: 8d6a3b2c80f72c6b
X-GitNews-Schema-Version: 0.1.0
X-GitNews-Data-Status: fixture
X-GitNews-Attempt: 1
X-GitNews-Signature: t=1784653200,v1=5257a869e7ecebeda32affa62cdca3fa51cad7e77a0e56ff536d0ce8e108d8bd
```

`X-GitNews-Delivery` is unique per attempt. `X-GitNews-Update-Id` is identical across retries of
the same batch — that is the one to deduplicate on, together with per-event `version`.

---

## 5. Signature verification

Every payload is signed with HMAC-SHA256 using your subscription secret.

**Signed string:** the request timestamp, a literal `.`, then the **raw request body**:

```text
signed_payload = "{t}.{raw_body}"
signature      = hex( HMAC_SHA256(secret, signed_payload) )
```

The timestamp is in the `t=` field of `X-GitNews-Signature`. It is inside the signature
specifically so a captured payload cannot be replayed later with a fresh timestamp.

### 5.1 Verify like this

```python
import hashlib
import hmac
import time


def verify(secret: str, header: str, raw_body: bytes, tolerance: int = 300) -> bool:
    """Return True if the delivery is authentic and recent."""
    parts = dict(p.split("=", 1) for p in header.split(","))
    timestamp, provided = parts["t"], parts["v1"]

    # Reject stale deliveries before doing anything else: this is the replay window.
    if abs(time.time() - int(timestamp)) > tolerance:
        return False

    signed = timestamp.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()

    # Constant-time: a plain == leaks the correct prefix through timing.
    return hmac.compare_digest(expected, provided)
```

```javascript
import { createHmac, timingSafeEqual } from "node:crypto";

export function verify(secret, header, rawBody, tolerance = 300) {
  const parts = Object.fromEntries(header.split(",").map((p) => p.split("=")));
  const { t, v1 } = parts;

  if (Math.abs(Date.now() / 1000 - Number(t)) > tolerance) return false;

  const expected = createHmac("sha256", secret)
    .update(`${t}.`)
    .update(rawBody)
    .digest("hex");

  const a = Buffer.from(expected, "hex");
  const b = Buffer.from(v1, "hex");
  return a.length === b.length && timingSafeEqual(a, b);
}
```

### 5.2 Four ways to get this wrong

- **Verifying a re-serialized body.** Sign the bytes you received. Parsing to JSON and
  re-serializing changes whitespace and key order, and the signature will not match.
- **Using `==`.** String comparison short-circuits on the first differing byte and leaks the
  correct prefix through response timing. Use a constant-time comparison.
- **Skipping the timestamp check.** Without it the signature proves authenticity but not freshness,
  and an old delivery can be replayed indefinitely.
- **Trusting the payload before verifying.** Verify first, parse second. A payload is untrusted
  input until the HMAC checks out.

### 5.3 Rotation

`POST /v1/subscriptions/{id}/rotate-secret` issues a new secret and keeps the old one valid for one
hour. Both signatures are sent during the overlap (`v1=` for the new secret, `v1=` repeated for the
old), so a deployment can roll without dropping deliveries.

---

## 6. Delivery, retries, and failure

**Respond `2xx` within 5 seconds.** Any other status, a timeout, a TLS failure, or a connection
error is a failure and is retried. Acknowledge first and do your work asynchronously — a slow
consumer looks identical to a broken one.

Retry schedule, jittered by up to ±20% to avoid synchronized retry storms:

| Attempt | Delay after previous |
|---:|---|
| 1 | immediate |
| 2 | 30 s |
| 3 | 2 min |
| 4 | 10 min |
| 5 | 30 min |
| 6 | 2 h |
| 7 | 6 h |
| 8 | 12 h |

After attempt 8 the delivery is abandoned and recorded as failed. After **50 consecutive** failed
deliveries the subscription moves to `paused` and a notification is sent to the owning account.
Nothing is lost: the ledger is complete, and everything missed can be replayed.

Endpoint requirements: HTTPS with a valid certificate; a public address (not a private, loopback,
or link-local range); no redirects followed.

---

## 7. Replay

Because the ledger is the source of truth, missed deliveries are always recoverable.

```bash
curl -X POST https://relay.git-news.local/v1/subscriptions/sub_.../replay \
  -H "Authorization: Bearer $GIT_NEWS_TOKEN" \
  -d '{"from_update_id": "upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W"}'
```

Accepts `from_update_id` or `from_commit`. Replayed deliveries are signed identically, carry
`X-GitNews-Attempt: 1` with a fresh `X-GitNews-Delivery`, and keep their original
`X-GitNews-Update-Id` — so an idempotent consumer absorbs them without special handling.

The `t=` timestamp on a replay is the time of *sending*, not the time of the original batch.
Otherwise every replay would fail a correctly implemented freshness check.

Or skip the relay entirely and read the ledger:

```bash
git log --since="6 hours ago" --name-only -- updates/
```

---

## 8. Idempotency

Delivery is **at-least-once**. Assume duplicates.

On **per-event** deliveries, deduplicate on `(event_id, event_version)`. `version` is monotonic per
event and does not increment for `metadata_only` changes, so a redelivery carries an identical
pair. Store the highest version processed per event and drop anything not greater — that also
protects you from out-of-order arrival, which retries make possible.

On **batch** deliveries, deduplicate on `id`, the update ULID, which is identical across retries of
the same batch. Then reconcile against the manifest, which is the authoritative per-event record.

Deduplicating on `X-GitNews-Delivery` does not work in either case — it is unique per attempt, so
retries look like new deliveries.

---

## 9. Security

The webhook path is the most attackable surface in this system: it is the one place where GIT News
initiates a connection to somebody else's infrastructure, carrying a secret.

**Your obligations.**

- Verify every signature before parsing. Treat an unverified payload as hostile input.
- Store the secret as a secret. Never log it, never echo it in an error, never commit it.
- Do not act on `manifest_url` or `path` by concatenating them into a filesystem path. They are
  repository-relative URLs; validate them before use.
- Return quickly and do the work elsewhere.

**Ours.**

- Payloads contain no source document text beyond published quotation limits, so a webhook is never
  a channel for republishing content the ledger may not distribute
  ([SOURCES.md §7](SOURCES.md#7-fingerprints-are-public-text-is-not)).
- Payload content is generated from validated records only. Text from a source document never
  reaches a payload field uninspected — see the prompt-injection policy in
  [SECURITY.md](../SECURITY.md).
- Subscriptions cannot request data absent from the public repository. There is no privileged tier.

Report a signature bypass or a verification flaw **privately**. Do not open a public issue — see
[SECURITY.md](../SECURITY.md).

---

## See also

- [SUBSCRIBE.md](SUBSCRIBE.md) — mechanisms compared, filter vocabulary
- [STREAMING.md](STREAMING.md) — SSE, for continuous rather than batched consumption
- [DATA_MODEL.md §9](DATA_MODEL.md#9-update-manifest) — the manifest a payload summarizes
- [SECURITY.md](../SECURITY.md) — reporting, threat model
- [STATUS.md](../STATUS.md) — what actually runs today
