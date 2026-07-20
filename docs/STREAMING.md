# Streaming

> **Status: specification.** This component is not implemented. See [STATUS.md](../STATUS.md).
>
> No stream service exists. `stream.git-news.local` is a placeholder and does not resolve. No
> connection has ever been served. The specification below is a design.

---

## 1. Connect

```bash
curl -N \
  -H "Accept: text/event-stream" \
  "https://stream.git-news.local/v1/events?topic=technology&importance_gte=0.8"
```

Server-Sent Events over a long-lived HTTP response. No authentication is required for the public
stream; an authenticated connection gets a higher concurrent-connection allowance and nothing else.
There is no privileged content.

SSE rather than WebSocket because the traffic is one-directional. A stream of published changes has
no client-to-server channel to justify a bidirectional protocol, and SSE brings automatic
reconnection, a standard resumption mechanism, and plain HTTP semantics — proxies, compression,
and `curl` all work without adaptation.

### Query parameters

| Parameter | Type | Meaning |
|---|---|---|
| `topic` | repeatable | Deliver only events carrying this tag |
| `location` | repeatable | ISO 3166 code; match against `locations[]` |
| `status` | repeatable | Deliver only events in these statuses |
| `change_type` | repeatable | Deliver only these change types |
| `importance_gte` | score | Minimum stored `importance` |
| `confidence_gte` | score | Minimum event confidence |
| `language` | repeatable | BCP 47 tag |

Repeatable parameters are OR within a parameter and AND across parameters:
`?topic=science&topic=technology&importance_gte=0.8` means *(science OR technology) AND importance
≥ 0.8*.

Filter semantics are shared with webhooks — including the two behaviours that surprise people:
corrections and retractions bypass your importance floor, and `metadata_only` is never delivered.
See [SUBSCRIBE.md §8](SUBSCRIBE.md#8-filters).

---

## 2. Message format

```text
event: event.modified
id: upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W

data: {"event_id":"evt_01K0A2Z6RMTH7N4J9W8G5A2M1P","version":7}
```

The `id:` field is the **update ULID**, not an event ID. It identifies the batch, which is what
resumption is keyed on. Several messages in one batch therefore share an `id:` — that is correct
and intended: resuming from that ID replays the whole batch, and consumers are idempotent
([§5](#5-idempotency)).

`data:` is a single-line compact JSON object. Minimal by design: an event ID, a version, and enough
context to decide whether to fetch. The full record is public at a stable path, and inlining it
would make the stream a bandwidth problem rather than a notification.

### 2.1 Message types

| `event:` | Emitted when |
|---|---|
| `event.added` | A new event entered the feed |
| `event.modified` | Material information changed |
| `event.confirmed` | The event reached `confirmed` |
| `event.corrected` | A correction was published |
| `event.superseded` | A newer event replaced this one |
| `event.merged` | Event clusters were consolidated |
| `event.split` | An event was separated into distinct events |
| `event.retracted` | The event was withdrawn |
| `event.rank_changed` | Stored `importance` moved by ≥ 0.01 |
| `event.removed` | The event left the active window |
| `update.published` | A batch completed. One per batch, sent last |
| `stream.hello` | First message on connect |
| `stream.heartbeat` | Keepalive, every 20 s while idle |

There is no `event.metadata_only`. It is recorded in the manifest and never streamed.

### 2.2 Fuller payloads

`update.published` closes each batch and carries the batch summary, so a consumer that only wants
to know "something happened, go pull" can subscribe to this type alone:

```text
event: update.published
id: upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W

data: {"update_id":"upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W","commit":"8d6a3b2c80f72c6b","counts":{"added":14,"modified":9,"corrected":1,"retracted":1},"manifest_url":"/updates/2026/07/19/1840.jsonl"}
```

```text
event: stream.hello

data: {"schema_version":"0.1.0","data_status":"fixture","commit":"8d6a3b2c80f72c6b","heartbeat_seconds":20,"resume_window_hours":24}
```

```text
event: stream.heartbeat

data: {"at":"2026-07-19T19:00:20Z"}
```

Heartbeats exist because an idle SSE connection is indistinguishable from a dead one to every
intermediate proxy on the path. Twenty seconds is below the common 30-second idle timeout.

---

## 3. Resumption

On reconnect, send the last ID you processed:

```text
Last-Event-ID: upd_01K0A2Z6RMTH7N4J9W8G5A2Q1W
```

The stream replays everything **after** that update, then continues live. Browser `EventSource`
sends this header automatically; other clients must set it.

ULIDs are monotonic, so "everything after this one" is exact and requires no clock agreement
between client and server. This is the same resumption key the API uses as `sinceUpdateId` — see
[API.md §4](API.md#4-examples).

**The resume window is 24 hours.** Past that, the server responds `409 Conflict` with:

```json
{"error":"resume_window_exceeded","resume_window_hours":24,"reconcile":"git"}
```

Reconcile from the ledger, which has no window:

```bash
git log --since="3 days ago" --name-only -- updates/
```

A bounded replay buffer is deliberate. Making the stream service durable for arbitrary history
would duplicate a job Git already does perfectly, and the fallback is a repository clone rather
than data loss.

---

## 4. Client

```python
# Standard library only. `requests` with stream=True works the same way.
import json
import urllib.request


def stream(url: str, last_id: str | None = None):
    headers = {"Accept": "text/event-stream"}
    if last_id:
        headers["Last-Event-ID"] = last_id

    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request) as response:
        name, data, event_id = None, None, last_id
        for raw in response:
            line = raw.decode("utf-8").rstrip("\n")
            if line == "":                       # blank line terminates a message
                if name and data:
                    yield name, event_id, json.loads(data)
                name, data = None, None
                continue
            field, _, value = line.partition(":")
            value = value.lstrip(" ")
            if field == "event":
                name = value
            elif field == "data":
                data = value
            elif field == "id":
                event_id = value                 # persist this; it is your resume point
```

Persist `event_id` **after** processing the message, not on receipt. Persisting on receipt means a
crash mid-processing loses the message permanently, because resumption starts after an ID you never
actually handled.

---

## 5. Idempotency

Delivery is **at-least-once**. Reconnection replays the tail of a batch, and a batch may be
partially delivered before a connection drops.

Deduplicate on `(event_id, version)`. Store the highest version processed per event and drop
anything not greater. Deduplicating on the SSE `id:` alone does not work — one update ID covers
many messages.

---

## 6. Limits

| | Anonymous | Authenticated |
|---|---:|---:|
| Concurrent connections per IP | 4 | 32 |
| Maximum connection lifetime | 6 h | 6 h |
| Heartbeat interval | 20 s | 20 s |
| Resume window | 24 h | 24 h |

Connections are closed at the lifetime limit with a normal end of response. Reconnect with
`Last-Event-ID`; nothing is lost. A bounded lifetime keeps a deploy from requiring an indefinite
drain, and it forces every client to exercise its reconnect path regularly rather than discovering
it is broken during an incident.

**When the server is shedding load** it sends `retry:` with a longer interval before closing.
Honour it. `EventSource` does so automatically.

---

## 7. When not to use SSE

SSE is for reacting within seconds to a modest, filtered slice of the feed. It is the wrong tool
for three common cases:

| You want | Use |
|---|---|
| The full unfiltered firehose | Mirror the repository. `git pull` every five minutes gets you everything, verifiably, with no connection to maintain. |
| Batch or historical processing | `updates/**/*.jsonl` in a clone. Complete, ordered, and seekable. |
| Guaranteed delivery to a service that may be down for hours | [Webhooks](WEBHOOKS.md), which retry for 24 hours, or Git, which never forgets. |

The stream is a notification channel over data that is already public and already complete
elsewhere. Treating it as a system of record is a mistake the 24-hour resume window is designed to
make obvious early rather than during an outage.

---

## See also

- [SUBSCRIBE.md](SUBSCRIBE.md) — mechanisms compared, filter vocabulary
- [WEBHOOKS.md](WEBHOOKS.md) — push delivery with retries and signatures
- [API.md](API.md) — query interface, same resumption key
- [DATA_MODEL.md §9](DATA_MODEL.md#9-update-manifest) — the manifest behind `update.published`
- [STATUS.md](../STATUS.md) — what actually runs today
