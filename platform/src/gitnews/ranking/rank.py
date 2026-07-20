"""Ordered ranking artifacts: ``rankings/global.json`` and ``rankings/<topic>.json``.

This is the only place in the system where time enters a published number. Events carry
time-independent ``importance``; a ranking carries ``freshness`` and ``rank_score``, which decay
against the build time. Ranking files are regenerated wholesale on every build, so the churn that
buys is contained in nine files instead of being spread across every event record (ADR-0006).

**Why importance is recomputed here rather than copied.** ``ranking.schema.json`` states the
requirement plainly: *"A consumer can recompute every rank_score in it from the events alone."*
A ranking file publishes the weights it used and the per-feature contributions they produced, so
its ``importance`` must be the value those weights actually produce -- otherwise the file's own
three published quantities contradict each other. For the ``global`` profile this is the same
number the event file stores, since it is the same weights over the same features; for a topic
profile it cannot be, because the event stores one importance and there are nine weightings.

**Sort order** (DATA_MODEL §20): ``rank_score`` descending, then ``last_updated`` descending, then
``event_id`` ascending. Total, because event IDs are unique -- so the output cannot depend on the
order events arrived in, which is the property the byte-identical rebuild gate rests on.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

from gitnews.core import clamp, sorted_records, to_epoch_ms, validate_ts
from gitnews.ranking.explain import explain
from gitnews.ranking.profiles import GLOBAL_PROFILE, weights_for
from gitnews.ranking.score import freshness as compute_freshness
from gitnews.ranking.score import rank_score as compute_rank_score
from gitnews.schemas import SCHEMA_VERSION, validate_or_raise

__all__ = [
    "RANKING_FILES",
    "build_all_rankings",
    "build_ranking",
    "event_path",
    "rank_events",
    "ranking_path",
    "select_for_profile",
]

Event = Mapping[str, Any]

#: Repository paths of the nine published ranking artifacts, in profile order.
RANKING_FILES: Final[tuple[str, ...]] = tuple(
    f"rankings/{name}.json"
    for name in (
        "business",
        "climate",
        "global",
        "health",
        "politics",
        "science",
        "security",
        "technology",
        "world",
    )
)


def ranking_path(profile: str) -> str:
    """Repository-relative path of a profile's ranking artifact."""
    return f"rankings/{profile}.json"


def event_path(event: Event) -> str:
    """Repository-relative path of an event file, partitioned by ``first_seen`` to the hour.

    Sliced out of the canonical timestamp string rather than parsed and reformatted. The timestamp
    format is regex-enforced at the schema boundary, so its field positions are fixed, and a
    parse/format round trip would introduce a timezone conversion that can only ever move a file
    -- and a moved file appears in a diff as a delete plus an add, misreporting an updated event
    as a removed one (guide §17.2, BUILD_PLAN 2.4).
    """
    first_seen = validate_ts(str(event["first_seen"]))
    year, month, day, hour = (
        first_seen[0:4],
        first_seen[5:7],
        first_seen[8:10],
        first_seen[11:13],
    )
    return f"events/{year}/{month}/{day}/{hour}/{event['id']}.json"


def select_for_profile(events: Iterable[Event], profile: str = GLOBAL_PROFILE) -> list[Event]:
    """Events that belong in ``profile``'s ranking.

    Membership is by tag, not by a single primary topic, so one event may appear in several
    rankings at different positions (RANKING.md §8). ``global`` takes everything.

    Retracted and dismissed events are excluded. They are terminal states meaning the record is
    no longer supported or was never news; ranking them would put a withdrawn claim in a feed
    whose entire purpose is what currently matters. They remain in ``events/`` and in history --
    exclusion from a view is not deletion (README, "History over overwrite").
    """
    selected = []
    for event in events:
        if str(event.get("status")) in ("retracted", "dismissed"):
            continue
        if profile == GLOBAL_PROFILE or profile in (event.get("topics") or ()):
            selected.append(event)
    return selected


def _sort_key(entry: Mapping[str, Any]) -> tuple[float, int, str]:
    """``rank_score`` desc, ``last_updated`` desc, ``event_id`` asc -- as a single ascending key.

    Descending fields are negated rather than sorted in separate passes: one sort with one total
    key cannot be broken by a future reader who reorders the passes, and ``last_updated`` negates
    cleanly once it is epoch milliseconds.
    """
    return (-entry["rank_score"], -to_epoch_ms(entry["_last_updated"]), entry["event_id"])


def rank_events(
    events: Iterable[Event],
    profile: str = GLOBAL_PROFILE,
    build_time: str = "",
) -> list[dict[str, Any]]:
    """Rank ``events`` under ``profile`` at ``build_time``, returning ordered ranking entries.

    ``build_time`` is a required input in practice and typed with a default only so the signature
    reads left to right; an empty value raises through :func:`validate_ts`. It is never defaulted
    to the wall clock -- ``datetime.now()`` anywhere in this path would make two builds from one
    store produce different bytes (guide §16.2).

    Each entry validates against ``ranking.schema.json``'s ``RankingEntry`` as part of the
    enclosing document in :func:`build_ranking`; this function returns them unwrapped so a caller
    can rank without publishing.
    """
    validate_ts(build_time)

    entries: list[dict[str, Any]] = []
    for event in select_for_profile(events, profile):
        breakdown = explain(event, profile)
        last_updated = validate_ts(str(event["last_updated"]))
        freshness = compute_freshness(last_updated, build_time)
        entries.append(
            {
                "event_id": str(event["id"]),
                "rank": 0,  # assigned after sorting
                "rank_score": compute_rank_score(breakdown.importance, freshness),
                "importance": breakdown.importance,
                "freshness": freshness,
                # Clamped rather than copied raw: the entry declares Score (0..1), and a store
                # row carrying an out-of-range confidence must not be able to fail the ranking
                # gate on a field the ranking merely republishes.
                "confidence": clamp(float(event.get("confidence", 0.0))),
                "headline": str(event["headline"]),
                "path": event_path(event),
                "components": breakdown.components(),
                # Sort input only; stripped before the entry is published. last_updated is not a
                # RankingEntry field -- it lives on the event, and duplicating it into the ranking
                # would create a second place for one fact to live (the ADR-0008 lesson).
                "_last_updated": last_updated,
            }
        )

    ordered = sorted_records(entries, key=_sort_key)
    for position, entry in enumerate(ordered, start=1):
        entry["rank"] = position
        del entry["_last_updated"]
    return ordered


def build_ranking(
    events: Iterable[Event],
    profile: str,
    build_time: str,
    build_id: str,
    *,
    data_status: str = "fixture",
) -> dict[str, Any]:
    """A complete ranking artifact, validated against ``ranking.schema.json``.

    ``data_status`` defaults to ``"fixture"``. Defaulting to ``"live"`` would mean a caller who
    forgot the argument published synthetic events labelled as real news, which BUILD_PLAN 2.10
    calls non-negotiable; defaulting to ``"fixture"`` means the same mistake merely mislabels real
    data as synthetic, which is recoverable and visible.

    Validation happens here rather than at the publisher so an invalid ranking cannot reach the
    commit at all (guide §16.3 step 4: no invalid artifact is ever committed).
    """
    document = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": validate_ts(build_time),
        "build_id": build_id,
        "data_status": data_status,
        "profile": profile,
        "weights": weights_for(profile),
        "entries": rank_events(events, profile, build_time),
    }
    validate_or_raise(document, "ranking")
    return document


def build_all_rankings(
    events: Sequence[Event],
    build_time: str,
    build_id: str,
    *,
    data_status: str = "fixture",
) -> dict[str, dict[str, Any]]:
    """Every published ranking artifact, keyed by repository path.

    All nine are emitted on every build, including empty ones. A topic ranking that disappeared
    when no event carried its tag would make the repository layout depend on the day's news, and a
    consumer polling ``rankings/climate.json`` would get a 404 that is indistinguishable from a
    publication failure.
    """
    return {
        ranking_path(profile): build_ranking(
            events, profile, build_time, build_id, data_status=data_status
        )
        for profile in (path.removeprefix("rankings/").removesuffix(".json") for path in RANKING_FILES)
    }
