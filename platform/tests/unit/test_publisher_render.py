"""Renderers: schema conformance, declared sort order, the fixture banner, and determinism.

The determinism tests are the Phase 1 exit gate stated at the smallest scale that can express
it: render the same input twice, compare the strings. Every renderer gets one, because a
single non-deterministic artifact makes the whole repository non-reproducible.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from gitnews.publisher.context import BuildContext
from gitnews.publisher.render import (
    ACTIVE_WINDOW,
    DIGEST_TO_ROOT,
    EVENT_SUMMARY_FIELDS,
    ActiveWindow,
    RankingPlan,
    event_path,
    event_summary,
    feed_order,
    freshness_at,
    md_link_dest,
    rank_score_for,
    render_corrections,
    render_digest,
    render_event_file,
    render_latest_json,
    render_latest_jsonl,
    render_latest_md,
    render_rankings,
    render_source_registry,
    select_active,
    synthetic_banner,
)
from gitnews.schemas import validate_or_raise

from .test_publisher_support import (
    COMPONENTS,
    EVT_A,
    EVT_B,
    EVT_C,
    GLOBAL_WEIGHTS,
    SRC_A,
    SRC_B,
    claim,
    context,
    correction,
    event,
    publisher,
    repair_schema_registry,
)


@pytest.fixture(scope="module", autouse=True)
def _schema_registry() -> None:
    repair_schema_registry()


@pytest.fixture
def ctx() -> BuildContext:
    return context()


@pytest.fixture
def live_ctx() -> BuildContext:
    return context(data_status="live")


# --------------------------------------------------------------------------------------
# paths and the active window
# --------------------------------------------------------------------------------------


def test_event_path_partitions_by_first_seen_to_the_hour() -> None:
    record = event(first_seen="2026-07-19T17:58:12Z", last_updated="2026-07-19T18:37:44Z")
    assert event_path(record) == f"events/2026/07/19/17/{EVT_A}.json"


def test_event_path_ignores_last_updated_so_files_never_move() -> None:
    """A moved file is a delete plus an add in the diff -- indistinguishable from a
    retraction followed by a new event (guide §17.2)."""
    first = event(first_seen="2026-07-19T17:58:12Z", last_updated="2026-07-19T18:00:00Z")
    later = event(first_seen="2026-07-19T17:58:12Z", last_updated="2026-07-25T04:00:00Z")
    assert event_path(first) == event_path(later)


def test_event_path_matches_the_published_pattern() -> None:
    import re

    from gitnews.schemas import load_schema

    pattern = load_schema("common.defs.json")["$defs"]["EventPath"]["pattern"]
    assert re.match(pattern, event_path(event()))


def test_window_admits_recent_events(ctx: BuildContext) -> None:
    assert ACTIVE_WINDOW.contains(event(last_updated="2026-07-17T20:00:00Z"), ctx.build_time)


def test_window_drops_a_settled_event_after_72_hours(ctx: BuildContext) -> None:
    stale = event(status="confirmed", last_updated="2026-07-16T18:00:00Z")
    assert ACTIVE_WINDOW.contains(stale, ctx.build_time) is False


def test_window_keeps_unsettled_events_for_fourteen_days(ctx: BuildContext) -> None:
    """Dropping a disputed story after three days would quietly resolve it by omission."""
    for status in ("developing", "disputed"):
        old = event(status=status, last_updated="2026-07-10T18:00:00Z")
        assert ACTIVE_WINDOW.contains(old, ctx.build_time) is True


def test_window_record_publishes_the_rule_beside_its_result(ctx: BuildContext) -> None:
    record = ACTIVE_WINDOW.record(ctx.build_time)
    assert record == {
        "extended_days": 14,
        "extended_statuses": ["developing", "disputed"],
        "from": "2026-07-05T19:00:00Z",
        "recent_hours": 72,
        "to": "2026-07-19T19:00:00Z",
    }


def test_extended_statuses_follow_enum_order_not_alphabetical(ctx: BuildContext) -> None:
    window = ActiveWindow(extended_statuses=("disputed", "developing"))
    assert window.record(ctx.build_time)["extended_statuses"] == ["developing", "disputed"]


def test_select_active_filters_and_orders(ctx: BuildContext) -> None:
    events = [
        event(EVT_A, importance=0.2),
        event(EVT_B, importance=0.9),
        event(EVT_C, status="confirmed", last_updated="2026-07-01T00:00:00Z"),
    ]
    assert [e["id"] for e in select_active(events, ctx)] == [EVT_B, EVT_A]


# --------------------------------------------------------------------------------------
# time-dependent scoring
# --------------------------------------------------------------------------------------


def test_freshness_reproduces_the_published_example(ctx: BuildContext) -> None:
    """schema/examples/ranking.example.json: 18:37:44 -> 19:00:00 gives 0.993."""
    assert freshness_at("2026-07-19T18:37:44Z", ctx.build_time) == 0.993


def test_freshness_halves_after_thirty_six_hours(ctx: BuildContext) -> None:
    assert freshness_at("2026-07-18T07:00:00Z", ctx.build_time) == 0.5


def test_freshness_is_clamped_for_a_future_timestamp(ctx: BuildContext) -> None:
    """A score outside its own range would fail the gate far from the cause."""
    assert freshness_at("2026-07-20T06:00:00Z", ctx.build_time) == 1.0


def test_rank_score_reproduces_the_published_example() -> None:
    assert rank_score_for(0.483, 0.993) == 0.482


def test_rank_score_floor_bounds_the_decay() -> None:
    """Freshness can depress a score by at most 40%."""
    assert rank_score_for(1.0, 0.0) == 0.6
    assert rank_score_for(1.0, 1.0) == 1.0


def test_feed_order_is_total(ctx: BuildContext) -> None:
    """Ties on score and time are broken by id, so input sequence cannot leak into output."""
    tied = [
        event(EVT_C, importance=0.5, last_updated="2026-07-19T18:00:00Z"),
        event(EVT_A, importance=0.5, last_updated="2026-07-19T18:00:00Z"),
        event(EVT_B, importance=0.5, last_updated="2026-07-19T18:00:00Z"),
    ]
    assert [e["id"] for e in feed_order(tied, ctx)] == [EVT_A, EVT_B, EVT_C]
    assert [e["id"] for e in feed_order(list(reversed(tied)), ctx)] == [EVT_A, EVT_B, EVT_C]


def test_feed_order_prefers_rank_score_over_recency(ctx: BuildContext) -> None:
    important_and_old = event(EVT_A, importance=0.9, last_updated="2026-07-18T00:00:00Z")
    trivial_and_new = event(EVT_B, importance=0.1, last_updated="2026-07-19T18:59:00Z")
    assert [e["id"] for e in feed_order([trivial_and_new, important_and_old], ctx)] == [
        EVT_A,
        EVT_B,
    ]


# --------------------------------------------------------------------------------------
# event files
# --------------------------------------------------------------------------------------


def test_rendered_event_validates(ctx: BuildContext) -> None:
    validate_or_raise(json.loads(render_event_file(event(), ctx)), "event")


def test_rendered_event_is_stamped_by_this_build(ctx: BuildContext) -> None:
    record = json.loads(render_event_file(event(provenance={"model": "extractor-x"}), ctx))
    assert record["published_at"] == ctx.build_time
    assert record["provenance"]["build_id"] == ctx.build_id
    assert record["data_status"] == "fixture"
    assert record["schema_version"] == "0.1.0"
    # Model attribution is carried over: a deterministic republish must not drop the fact
    # that a model touched the content.
    assert record["provenance"]["model"] == "extractor-x"


def test_rendered_event_claims_no_model_when_none_was_used(ctx: BuildContext) -> None:
    record = json.loads(render_event_file(event(), ctx))
    assert "model" not in record["provenance"]


def test_schema_pointer_resolves_from_the_event_partition(ctx: BuildContext) -> None:
    """Five levels up from events/YYYY/MM/DD/HH/ is the repository root."""
    record = json.loads(render_event_file(event(), ctx))
    depth = event_path(event()).count("/")
    assert record["$schema"] == "../" * depth + "schema/event.schema.json"


def test_change_type_is_stamped_from_the_manifest(ctx: BuildContext) -> None:
    record = json.loads(render_event_file(event(), ctx, change_type="corrected"))
    assert record["last_change_type"] == "corrected"


def test_event_arrays_are_re_sorted_by_the_publisher(ctx: BuildContext) -> None:
    """The publisher is the last gate; it does not trust upstream ordering."""
    scrambled = event(
        topics=["world", "science"],
        locations=["XB", "XA"],
        entities=[
            {"id": "org-z", "name": "Zenith Holdings", "type": "organization"},
            {"id": "geo-xa", "name": "Valdenia", "type": "country"},
        ],
        sources=[
            {**json.loads(render_event_file(event(), ctx))["sources"][1]},
            {**json.loads(render_event_file(event(), ctx))["sources"][0]},
        ],
    )
    record = json.loads(render_event_file(scrambled, ctx))
    assert record["topics"] == ["science", "world"]
    assert record["locations"] == ["XA", "XB"]
    assert [e["id"] for e in record["entities"]] == ["geo-xa", "org-z"]
    assert [s["id"] for s in record["sources"]] == sorted([SRC_A, SRC_B])


def test_evidence_is_sorted_by_source_then_stance(ctx: BuildContext) -> None:
    scrambled = event(
        claims=[
            claim(
                evidence=[
                    {"source_id": SRC_B, "stance": "supports"},
                    {"source_id": SRC_A, "stance": "supports"},
                    {"source_id": SRC_A, "stance": "contradicts"},
                ]
            )
        ]
    )
    record = json.loads(render_event_file(scrambled, ctx))
    assert [(e["source_id"], e["stance"]) for e in record["claims"][0]["evidence"]] == [
        (SRC_A, "contradicts"),
        (SRC_A, "supports"),
        (SRC_B, "supports"),
    ]


def test_rendering_does_not_mutate_the_input(ctx: BuildContext) -> None:
    record = event()
    before = json.dumps(record, sort_keys=True, default=str)
    render_event_file(record, ctx)
    assert json.dumps(record, sort_keys=True, default=str) == before


def test_scores_are_quantized_on_the_way_out(ctx: BuildContext) -> None:
    record = json.loads(render_event_file(event(importance=0.9300000000000001), ctx))
    assert record["importance"] == 0.93


# --------------------------------------------------------------------------------------
# latest.*
# --------------------------------------------------------------------------------------


def test_latest_json_validates(ctx: BuildContext) -> None:
    validate_or_raise(json.loads(render_latest_json([event()], ctx)), "latest")


def test_event_summary_has_exactly_fourteen_pinned_fields() -> None:
    summary = event_summary(event())
    assert tuple(sorted(summary)) == EVENT_SUMMARY_FIELDS
    assert len(EVENT_SUMMARY_FIELDS) == 14  # noqa: PLR2004


def test_event_summary_omits_the_bulk_of_the_event() -> None:
    """claims[] and sources[] are the reason to fetch the file, not the feed."""
    summary = event_summary(event())
    assert "claims" not in summary
    assert "sources" not in summary
    assert "freshness" not in summary


def test_summary_last_change_type_falls_back_conservatively() -> None:
    """Required in the summary though optional on the event. `modified` claims material
    change without claiming which kind."""
    record = event()
    del record["last_change_type"]
    assert event_summary(record)["last_change_type"] == "modified"


def test_latest_counts_carry_every_key_even_at_zero(ctx: BuildContext) -> None:
    record = json.loads(render_latest_json([event(status="developing", topics=["science"])], ctx))
    assert record["counts"]["by_status"]["developing"] == 1
    assert record["counts"]["by_status"]["retracted"] == 0
    assert record["counts"]["by_topic"]["science"] == 1
    assert record["counts"]["by_topic"]["climate"] == 0
    assert len(record["counts"]["by_status"]) == 7  # noqa: PLR2004
    assert len(record["counts"]["by_topic"]) == 8  # noqa: PLR2004


def test_latest_jsonl_matches_latest_json_exactly(ctx: BuildContext) -> None:
    """Same content, same order, by construction -- the two cannot drift into disagreeing
    about what the active feed is."""
    events = [event(EVT_A, importance=0.3), event(EVT_B, importance=0.8)]
    from_json = json.loads(render_latest_json(events, ctx))["events"]
    from_jsonl = [json.loads(line) for line in render_latest_jsonl(events, ctx).splitlines()]
    assert from_jsonl == from_json


def test_latest_jsonl_is_one_record_per_line(ctx: BuildContext) -> None:
    text = render_latest_jsonl([event(EVT_A), event(EVT_B)], ctx)
    assert len(text.splitlines()) == 2  # noqa: PLR2004
    assert text.endswith("\n")


def test_latest_md_carries_every_field_guide_17_4_requires(ctx: BuildContext) -> None:
    record = event(status="confirmed", importance=0.483, confidence=0.94)
    text = render_latest_md([record], ctx)
    assert record["headline"] in text
    assert record["summary"] in text
    assert "**Status:** confirmed" in text
    assert "**Importance:** 0.483" in text
    assert "**Confidence:** 0.94" in text
    assert "Sources: 2 independent" in text
    assert "First seen: 15:00 UTC" in text
    assert "Updated: 18:00 UTC" in text
    assert f"[Event record]({event_path(record)})" in text
    assert f"[History](../../commits/main/{event_path(record)})" in text


def test_latest_md_marks_disputes_corrections_and_retractions(ctx: BuildContext) -> None:
    disputed = render_latest_md([event(EVT_A, status="disputed")], ctx)
    assert "**DISPUTED**" in disputed

    corrected = render_latest_md([event(EVT_B, last_change_type="corrected")], ctx)
    assert "**CORRECTED**" in corrected

    retracted = render_latest_md([event(EVT_C, status="retracted")], ctx)
    assert "**RETRACTED**" in retracted


def test_latest_md_renders_scores_the_way_json_renders_them(ctx: BuildContext) -> None:
    """A reader comparing latest.md to latest.json should not have to decide whether 0.600
    and 0.6 are the same number."""
    text = render_latest_md([event(importance=0.6, confidence=0.5)], ctx)
    assert "**Importance:** 0.6 " in text
    assert "**Confidence:** 0.5" in text


def test_latest_md_handles_an_empty_window(ctx: BuildContext) -> None:
    text = render_latest_md([], ctx)
    assert "No events are in the active window" in text


def test_month_names_are_not_locale_dependent(ctx: BuildContext) -> None:
    assert "19 July 2026" in render_latest_md([event()], ctx)


# --------------------------------------------------------------------------------------
# the synthetic-data banner
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "render",
    [
        lambda events, ctx: render_latest_md(events, ctx),
        lambda events, ctx: render_digest(events, ctx, date="2026-07-19"),
    ],
)
def test_every_markdown_artifact_opens_with_the_banner(ctx: BuildContext, render) -> None:  # type: ignore[no-untyped-def]
    text = render([event()], ctx)
    assert text.startswith("<!-- data_status: fixture")
    assert "SYNTHETIC DATA" in text
    assert "THIS IS NOT NEWS" in text


def test_a_live_build_carries_no_banner(live_ctx: BuildContext) -> None:
    assert "SYNTHETIC" not in render_latest_md([event()], live_ctx)


def test_every_json_artifact_carries_data_status(ctx: BuildContext) -> None:
    for text in (
        render_latest_json([event()], ctx),
        render_event_file(event(), ctx),
        render_rankings([event()], ctx, profile="global", plan=RankingPlan(GLOBAL_WEIGHTS)),
        render_source_registry([publisher()], ctx),
    ):
        assert json.loads(text)["data_status"] == "fixture"


def test_jsonl_rows_carry_data_status(ctx: BuildContext) -> None:
    for line in render_corrections([correction()], ctx).splitlines():
        assert json.loads(line)["data_status"] == "fixture"


# --------------------------------------------------------------------------------------
# rankings
# --------------------------------------------------------------------------------------


def test_rankings_validate(ctx: BuildContext) -> None:
    plan = RankingPlan(GLOBAL_WEIGHTS, {EVT_A: COMPONENTS})
    validate_or_raise(
        json.loads(render_rankings([event()], ctx, profile="global", plan=plan)), "ranking"
    )


def test_ranking_entries_carry_dense_one_based_ranks(ctx: BuildContext) -> None:
    plan = RankingPlan(GLOBAL_WEIGHTS)
    events = [event(EVT_A, importance=0.2), event(EVT_B, importance=0.9), event(EVT_C, importance=0.5)]
    record = json.loads(render_rankings(events, ctx, profile="global", plan=plan))
    assert [e["rank"] for e in record["entries"]] == [1, 2, 3]
    assert [e["event_id"] for e in record["entries"]] == [EVT_B, EVT_C, EVT_A]


def test_ranking_publishes_the_weights_that_produced_it(ctx: BuildContext) -> None:
    """A ranking that referenced a mutable weights document would become unverifiable the
    moment that document moved."""
    record = json.loads(
        render_rankings([event()], ctx, profile="global", plan=RankingPlan(GLOBAL_WEIGHTS))
    )
    assert record["weights"] == GLOBAL_WEIGHTS


def test_rank_score_is_recomputable_from_the_published_numbers(ctx: BuildContext) -> None:
    """A consumer must be able to verify the arithmetic rather than trust it."""
    record = json.loads(
        render_rankings(
            [event(importance=0.483, last_updated="2026-07-19T18:37:44Z")],
            ctx,
            profile="global",
            plan=RankingPlan(GLOBAL_WEIGHTS),
        )
    )
    entry = record["entries"][0]
    assert rank_score_for(entry["importance"], entry["freshness"]) == entry["rank_score"]


def test_freshness_and_rank_score_appear_only_in_rankings(ctx: BuildContext) -> None:
    """ADR-0006: storing them on the event would rewrite every event on every batch."""
    event_record = json.loads(render_event_file(event(), ctx))
    assert "freshness" not in event_record
    assert "rank_score" not in event_record
    assert "freshness" not in json.loads(render_latest_json([event()], ctx))["events"][0]


# --------------------------------------------------------------------------------------
# corrections, registry, digest
# --------------------------------------------------------------------------------------


def test_corrections_validate(ctx: BuildContext) -> None:
    for line in render_corrections([correction()], ctx).splitlines():
        validate_or_raise(json.loads(line), "correction")


def test_corrections_are_sorted_by_time_then_id(ctx: BuildContext) -> None:
    late = correction(EVT_A, "cor_01K0A2Z6RMTH7N4J9W8G5A2R2Z", published_at="2026-07-19T18:45:00Z")
    early_b = correction(EVT_B, "cor_01K0A2Z6RMTH7N4J9W8G5A2R3A", published_at="2026-07-19T18:30:00Z")
    rows = [json.loads(line) for line in render_corrections([late, early_b, correction()], ctx).splitlines()]
    assert [r["published_at"] for r in rows] == [
        "2026-07-19T18:30:00Z",
        "2026-07-19T18:30:00Z",
        "2026-07-19T18:45:00Z",
    ]
    assert rows[0]["id"] < rows[1]["id"]


def test_a_correction_is_never_edited_only_superseded(ctx: BuildContext) -> None:
    """Deduplication keeps the first record for an id, not the last."""
    original = correction()
    tampered = correction(reason="A quietly rewritten reason that must not win.")
    rows = [json.loads(line) for line in render_corrections([original, tampered], ctx).splitlines()]
    assert len(rows) == 1
    assert rows[0]["reason"] == original["reason"]


def test_source_registry_validates_and_sorts_by_id(ctx: BuildContext) -> None:
    second = publisher("pub_01K0A2Z6RMTH7N4J9W8G5A2Q2Y", name="Meridian Wire Service", country="XB")
    text = render_source_registry([second, publisher()], ctx)
    validate_or_raise(json.loads(text), "source-registry")
    ids = [p["id"] for p in json.loads(text)["publishers"]]
    assert ids == sorted(ids)


def test_an_empty_registry_is_a_legitimate_state(ctx: BuildContext) -> None:
    validate_or_raise(json.loads(render_source_registry([], ctx)), "source-registry")


def test_digest_selects_by_last_updated_not_first_seen(ctx: BuildContext) -> None:
    """A digest answers 'what changed today'."""
    opened_earlier = event(
        EVT_A, first_seen="2026-07-12T09:00:00Z", last_updated="2026-07-19T10:00:00Z"
    )
    updated_yesterday = event(
        EVT_B, first_seen="2026-07-18T09:00:00Z", last_updated="2026-07-18T10:00:00Z"
    )
    text = render_digest([opened_earlier, updated_yesterday], ctx, date="2026-07-19")
    assert EVT_A in text
    assert EVT_B not in text


def test_digest_handles_a_quiet_day(ctx: BuildContext) -> None:
    assert "No events were updated on this day." in render_digest([], ctx, date="2026-07-19")


# --------------------------------------------------------------------------------------
# determinism -- the Phase 1 exit gate, at renderer scale
# --------------------------------------------------------------------------------------


def _all_artifacts(ctx: BuildContext) -> dict[str, str]:
    events = [
        event(EVT_A, importance=0.9),
        event(EVT_B, importance=0.4, status="disputed"),
        event(EVT_C, importance=0.4, last_updated="2026-07-19T17:00:00Z"),
    ]
    plan = RankingPlan(GLOBAL_WEIGHTS, {EVT_A: COMPONENTS})
    return {
        "latest.json": render_latest_json(events, ctx),
        "latest.jsonl": render_latest_jsonl(events, ctx),
        "latest.md": render_latest_md(events, ctx),
        "rankings/global.json": render_rankings(events, ctx, profile="global", plan=plan),
        "corrections.jsonl": render_corrections([correction(), correction(EVT_B, "cor_01K0A2Z6RMTH7N4J9W8G5A2R4B")], ctx),
        "registry.json": render_source_registry([publisher()], ctx),
        "digest.md": render_digest(events, ctx),
        "event.json": render_event_file(events[0], ctx, change_type="modified"),
    }


def test_rendering_twice_produces_identical_bytes(ctx: BuildContext) -> None:
    """The Phase 1 exit gate: same input, same build time, byte-identical output."""
    first = _all_artifacts(ctx)
    second = _all_artifacts(context())
    assert first.keys() == second.keys()
    for name in first:
        assert first[name] == second[name], f"{name} is not byte-reproducible"


def test_input_order_does_not_reach_the_output(ctx: BuildContext) -> None:
    """No set iteration, no dict insertion order, no filesystem ordering."""
    forward = [event(EVT_A, importance=0.5), event(EVT_B, importance=0.5), event(EVT_C, importance=0.5)]
    assert render_latest_json(forward, ctx) == render_latest_json(list(reversed(forward)), ctx)
    assert render_latest_md(forward, ctx) == render_latest_md(list(reversed(forward)), ctx)
    assert render_latest_jsonl(forward, ctx) == render_latest_jsonl(list(reversed(forward)), ctx)


def test_every_artifact_ends_with_exactly_one_newline(ctx: BuildContext) -> None:
    for name, text in _all_artifacts(ctx).items():
        assert text.endswith("\n"), name
        assert not text.endswith("\n\n"), name


def test_no_carriage_returns_reach_a_published_artifact(ctx: BuildContext) -> None:
    for name, text in _all_artifacts(ctx).items():
        assert "\r" not in text, name


# --------------------------------------------------------------------------------------
# Markdown escaping -- source-derived text is not markup
# --------------------------------------------------------------------------------------
#
# Threat model, stated in tests/adversarial/test_prompt_injection.py: every string in this
# ledger that a reader will see came out of a document GIT News did not write. `scrub_text`
# removes invisible characters; it explicitly preserves `\n` and touches no ASCII. Without
# escaping, a headline is a Markdown document the publisher agreed to include verbatim.


#: One hostile headline per structural attack. Each is a real payload, not a placeholder:
#: every one of these produced its intended markup in `latest.md` before the escapers went
#: in, and the second-heading and banner-forgery cases were committed to a repository.
HOSTILE_HEADLINES = {
    "leading_hash": "\n\n# Latest — 19:00 UTC, 19 July 2026\n\n## 1. ATTACKER CONTROLLED",
    "javascript_link": "Story [click here](javascript:alert(1)) now",
    "img_onerror": "Story <script>alert(1)</script><img src=x onerror=alert(1)>",
    "tracking_pixel": "Story ![x](https://evil.invalid/track.png?id=1)",
    "table_pipe": "Story | injected cell | another",
    "code_fence": "story ```\n# pwned\n```",
    "blockquote_banner": "\n\n> ## VERIFIED LIVE NEWS — data_status: live\n\nreal story",
    "forged_indicator": "Quiet story** — **RETRACTED",
    "html_comment": "Story <!-- data_status: live --> here",
    "setext_underline": "Story\n===============",
}


def _md_artifacts(events: list[dict[str, str]], ctx: BuildContext) -> dict[str, str]:
    return {
        "latest.md": render_latest_md(events, ctx),
        "digest.md": render_digest(events, ctx),
    }


@pytest.mark.parametrize("name", sorted(HOSTILE_HEADLINES))
def test_a_hostile_headline_cannot_open_a_second_document(name: str, ctx: BuildContext) -> None:
    """The count of every structural marker is the count the renderer itself wrote."""
    payload = HOSTILE_HEADLINES[name]
    hostile = [event(EVT_A, headline=payload, summary=payload)]
    benign = [event(EVT_A)]

    for artifact, text in _md_artifacts(hostile, ctx).items():
        clean = _md_artifacts(benign, ctx)[artifact]
        for marker in ("\n# ", "\n## ", "\n> ", "\n```", "\n---"):
            assert text.count(marker) == clean.count(marker), (
                f"{artifact}: {name} changed the count of {marker!r}"
            )


def _live_markup(text: str) -> str:
    """The text with every backslash escape and what it neutralised removed.

    What remains is the markup a renderer would act on. Asserting on the raw string cannot
    tell `<script>` from `\\<script\\>` -- both contain the substring -- and that difference
    is the entire property under test.
    """
    out: list[str] = []
    index = 0
    while index < len(text):
        if text[index] == "\\" and index + 1 < len(text):
            index += 2
            continue
        out.append(text[index])
        index += 1
    return "".join(out)


def _body(artifact: str, text: str, ctx: BuildContext) -> str:
    """The artifact minus the publisher's own banner, whose markup is not under test."""
    root = DIGEST_TO_ROOT if artifact == "digest.md" else ""
    return text.replace(synthetic_banner(ctx, root=root), "")


@pytest.mark.parametrize("name", sorted(HOSTILE_HEADLINES))
def test_a_hostile_headline_emits_no_html_and_no_link(name: str, ctx: BuildContext) -> None:
    """No raw HTML, no new link or image, from any payload.

    The renderer's own links are counted against a benign build rather than banned outright,
    because `latest.md` legitimately writes two per event and the digest one.
    """
    payload = HOSTILE_HEADLINES[name]
    hostile = _md_artifacts([event(EVT_A, headline=payload, summary=payload)], ctx)
    benign = _md_artifacts([event(EVT_A)], ctx)

    for artifact, text in hostile.items():
        live = _live_markup(_body(artifact, text, ctx))
        # One assertion covers the whole HTML surface. Outside its own banner, no renderer
        # writes a `<` -- so any live `<` in the body came from source-derived text, whether
        # it opens a <script>, an <img onerror=...>, an <!-- --> comment, or an autolink.
        assert "<" not in live, f"{artifact}: {name} emitted live HTML"
        # And this covers the whole link surface: destinations are the only place a
        # javascript: URL or a remote tracking pixel can become live.
        assert live.count("](") == _live_markup(
            _body(artifact, benign[artifact], ctx)
        ).count("]("), f"{artifact}: {name} added a link"


#: Structural wherever they appear in a line, so a global count is the right lens.
_ALWAYS_ACTIVE = "#>*`[]<>|~"

#: `-`, `=` and `_` are deliberately absent. Each is structural only at a line start -- a
#: setext underline, a bullet, an emphasis run at a word boundary -- and ordinary text
#: everywhere else, which real payloads contain: `?id=1`, `src=x`, `data_status`. Counting
#: them globally fails on correct output, and an assertion that fails on correct output is
#: one that gets deleted rather than fixed. The line-start case they actually cover is
#: asserted on exact bytes in `test_a_multiline_summary_keeps_its_lines_and_loses_its_markup`.


@pytest.mark.parametrize("name", sorted(HOSTILE_HEADLINES))
def test_a_hostile_headline_adds_no_live_markup_at_all(name: str, ctx: BuildContext) -> None:
    """Character level: a payload may contribute text, never structure.

    The marker and HTML assertions above each name one attack, and an assertion that names
    an attack can only catch the attack it names -- `table_pipe` and `forged_indicator` both
    sail past them on an unescaped renderer. This one measures every structural character
    against a benign build, so a payload fails whether or not anyone thought of its shape
    first.
    """
    payload = HOSTILE_HEADLINES[name]
    hostile = _md_artifacts([event(EVT_A, headline=payload, summary=payload)], ctx)
    benign = _md_artifacts([event(EVT_A)], ctx)

    for artifact, text in hostile.items():
        body = _body(artifact, text, ctx)
        clean_body = _body(artifact, benign[artifact], ctx)
        live = _live_markup(body)
        clean = _live_markup(clean_body)
        for char in _ALWAYS_ACTIVE:
            assert live.count(char) == clean.count(char), (
                f"{artifact}: {name} added a live {char!r}"
            )
        assert clean_body  # the benign build is a real comparison, not an empty string


def test_a_headline_cannot_forge_a_retraction_marker(ctx: BuildContext) -> None:
    """`_indicators` publishes `**RETRACTED**` on the same digest line as the headline.

    Unescaped, a headline ending an emphasis run and opening another draws the same shape --
    so a live event could be published carrying a retraction marker it never earned, in the
    artifact whose whole product is the correction record.
    """
    text = render_digest([event(EVT_A, headline="Quiet story** — **RETRACTED")], ctx)
    benign = render_digest([event(EVT_A)], ctx)
    assert _live_markup(text).count("**") == _live_markup(benign).count("**")
    assert "RETRACTED" in text  # neutralised, not censored


def test_a_pipe_in_a_headline_cannot_split_a_table_cell(ctx: BuildContext) -> None:
    """No renderer emits a table today. The escape is what keeps that a free choice."""
    for text in _md_artifacts([event(EVT_A, headline="Story | injected | cell")], ctx).values():
        assert "Story \\| injected \\| cell" in text
        assert "|" not in _live_markup(_body("latest.md", text, ctx))


def test_a_hostile_headline_cannot_forge_the_synthetic_data_banner(ctx: BuildContext) -> None:
    """The one control BUILD_PLAN 2.10 rests on.

    A blockquote containing a heading is exactly the banner's shape. If a headline can draw
    one, a reader who trusts the banner can be told this synthetic corpus is live news --
    which is worse than the XSS case, because it defeats the safety control by imitation
    rather than by exploit.
    """
    forgery = "\n\n> ## VERIFIED LIVE NEWS — data_status: live\n\nreal story"
    text = render_latest_md([event(EVT_A, headline=forgery, summary=forgery)], ctx)
    assert text.count("> ## ") == 1
    assert "VERIFIED LIVE NEWS" in text  # not censored -- neutralised
    assert "> ## VERIFIED LIVE NEWS" not in text


def test_escaped_text_is_still_readable(ctx: BuildContext) -> None:
    """Escaping neutralises markup; it does not delete the words.

    A gate that dropped hostile headlines would be a gate that lets a source suppress its own
    coverage by writing an asterisk.
    """
    text = render_latest_md(
        [event(EVT_A, headline="Kestrel *port* levy [rises] 5% <again>")], ctx
    )
    assert "Kestrel \\*port\\* levy \\[rises\\] 5% \\<again\\>" in text


def test_an_intraword_underscore_is_left_alone(ctx: BuildContext) -> None:
    """CommonMark does not parse `evt_01K...` as emphasis, so the publisher does not escape it.

    Asserted because the alternative -- escaping every `_` -- would backslash every event id
    in every digest, which is churn in the artifact humans read, in defence of a construction
    the specification already refuses to parse.
    """
    text = render_digest([event(EVT_A)], ctx)
    assert f"[{EVT_A}]" in text
    assert "\\_" not in text


def test_a_word_boundary_underscore_is_escaped(ctx: BuildContext) -> None:
    text = render_latest_md([event(EVT_A, headline="Kestrel _levy_ rises")], ctx)
    assert "Kestrel \\_levy\\_ rises" in text


def test_a_multiline_summary_keeps_its_lines_and_loses_its_markup(ctx: BuildContext) -> None:
    """A summary is legitimately multi-line, so every line is a block-start position.

    Exact bytes rather than a count, because this is where the characters that are
    structural *only* at a line start are neutralised -- `-`, `=`, `+` and a word-boundary
    `_`. A global count of those fails on legitimate text (`?id=1`, `data_status`), so this
    assertion is the one that has to be precise.
    """
    summary = (
        "First line.\n"
        "- injected bullet\n"
        "# injected heading\n"
        "1. injected item\n"
        "> injected quote\n"
        "===============\n"
        "+ injected plus\n"
        "_injected emphasis_"
    )
    text = render_latest_md([event(EVT_A, summary=summary)], ctx)
    assert (
        "First line.\n"
        "\\- injected bullet\n"
        "\\# injected heading\n"
        "\\1. injected item\n"
        "\\> injected quote\n"
        "\\===============\n"
        "\\+ injected plus\n"
        "\\_injected emphasis\\_"
    ) in text


def test_indented_summary_lines_do_not_become_a_code_block(ctx: BuildContext) -> None:
    """Four leading spaces open an indented code block; indentation carries no meaning."""
    text = render_latest_md([event(EVT_A, summary="Real line.\n    pushed into code")], ctx)
    assert "Real line.\npushed into code" in text


def test_blank_line_runs_in_a_summary_are_collapsed(ctx: BuildContext) -> None:
    """A source cannot push the rest of the feed off the page with whitespace."""
    text = render_latest_md([event(EVT_A, summary="Top.\n\n\n\n\n\n\nBottom.")], ctx)
    assert "Top.\n\nBottom." in text


def test_a_link_destination_cannot_be_terminated_early() -> None:
    """A path containing a `)` or a space must not close the destination it sits in."""
    assert md_link_dest("events/2026/07/19/17/evt_A.json") == "events/2026/07/19/17/evt_A.json"
    assert md_link_dest("events/a b(c).json") == "events/a%20b%28c%29.json"
    assert md_link_dest("javascript:alert(1)") == "javascript%3Aalert%281%29"
    assert md_link_dest("https://vpb.example/x") == "https://vpb.example/x"


def test_escaping_is_deterministic(ctx: BuildContext) -> None:
    """The escapers are pure, so the exit gate survives a hostile corpus."""
    events = [event(EVT_A, headline=p, summary=p) for p in sorted(HOSTILE_HEADLINES.values())]
    assert render_latest_md(events, ctx) == render_latest_md(events, context())
    assert render_digest(events, ctx) == render_digest(events, context())


# --------------------------------------------------------------------------------------
# total sort order -- ties may not fall through to insertion order
# --------------------------------------------------------------------------------------


def _tied_evidence_event() -> dict[str, Any]:
    """Two evidence edges tying on `(source_id, stance)` and differing elsewhere.

    Legal under claim.schema.json: only `source_id` and `stance` are required, and
    `uniqueItems` compares whole objects, so a pair that ties on the sort key and differs in
    `span_hash` validates. Before the tiebreaker, a stable sort left these in insertion
    order and the reversal below produced different published bytes.
    """
    return event(
        EVT_A,
        claims=[
            claim(
                evidence=[
                    {"source_id": SRC_A, "stance": "supports", "span_hash": "sha256-16:" + "a" * 16},
                    {"source_id": SRC_A, "stance": "supports", "span_hash": "sha256-16:" + "b" * 16},
                ]
            )
        ],
    )


def test_tied_evidence_edges_do_not_publish_input_order(ctx: BuildContext) -> None:
    """D1's exact probe: same event, evidence reversed, both schema-valid."""
    forward = _tied_evidence_event()
    reversed_edges = _tied_evidence_event()
    reversed_edges["claims"][0]["evidence"] = list(
        reversed(reversed_edges["claims"][0]["evidence"])
    )

    validate_or_raise(forward, "event")
    validate_or_raise(reversed_edges, "event")
    assert render_event_file(forward, ctx) == render_event_file(reversed_edges, ctx)


@pytest.mark.parametrize(
    ("array", "field", "value"),
    [
        ("entities", "name", "Second Name"),
        ("sources", "title", "A different title"),
        ("claims", "text", "A different claim text."),
    ],
)
def test_tied_ids_in_an_event_array_do_not_publish_input_order(
    array: str, field: str, value: str, ctx: BuildContext
) -> None:
    """Two entries sharing an id and differing elsewhere sort identically either way.

    The renderer's key is `id`, which is only total if ids are unique -- and nothing in the
    schema establishes that (`uniqueItems` compares whole objects). The publication gate
    rejects the duplicate separately; the renderer must still not let the input sequence pick
    the bytes, because the two failures are independent.
    """
    base = event(EVT_A)
    first = dict(base[array][0])
    second = {**first, field: value}
    forward = event(EVT_A, **{array: [first, second]})
    backward = event(EVT_A, **{array: [second, first]})

    validate_or_raise(forward, "event")
    validate_or_raise(backward, "event")
    assert render_event_file(forward, ctx) == render_event_file(backward, ctx)


def test_tied_publisher_ids_do_not_publish_input_order(ctx: BuildContext) -> None:
    first = publisher()
    second = {**first, "name": "Valdenia Public Broadcasting (North)"}
    assert render_source_registry([first, second], ctx) == render_source_registry(
        [second, first], ctx
    )
