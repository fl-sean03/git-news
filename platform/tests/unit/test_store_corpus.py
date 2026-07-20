"""What the shipped fixture corpus actually demonstrates.

``test_store_fixture_store.py`` proves the loader rejects bad input. This file proves the
corpus is worth loading: that it contains the specific evidence shapes guide §35.3 asks
for, that the ten scenarios mean what they are named, and -- the part that matters most
in a public repository -- that nothing in it can be read as a statement about the real
world (BUILD_PLAN §2.10).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from gitnews.core import canonical_json, parse_ts
from gitnews.store import FixtureStore, ScenarioTimeline
from gitnews.store.scenario import SCENARIO_NAMES

#: Every country code in the corpus must be ISO 3166-1 *user-assigned*. XA, XB and XC are
#: permanently unassigned, so no synthetic record can be mistaken for a claim about a real
#: country. Subdivision codes hang off these.
FICTIONAL_COUNTRIES = frozenset({"XA", "XB", "XC"})

#: RFC 2606 reserves .example for documentation. Every URL in the corpus lives under it, so
#: a fixture URL can never resolve to a real publisher's page.
RESERVED_TLD = ".example"

EXPECTED_PUBLISHERS = {
    "Valdenia Public Broadcasting": "A",
    "Meridian Wire Service": "A",
    "The Kestrel Chronicle": "B",
    "Continental News Syndicate": "B",
    "Trade Signal Weekly": "C",
    "Openwire Aggregator": "D",
}


@pytest.fixture(scope="module")
def corpus(fixture_dir: Path) -> FixtureStore:
    return FixtureStore.from_directory(fixture_dir)


@pytest.fixture(scope="module")
def timeline(fixture_dir: Path) -> ScenarioTimeline:
    return ScenarioTimeline.from_directory(fixture_dir)


def _strings(node: Any, key: str | None = None) -> Iterator[tuple[str | None, str]]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _strings(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v, key)
    elif isinstance(node, str):
        yield key, node


# -- shape -------------------------------------------------------------------------------


def test_the_corpus_has_the_sizes_the_work_package_specifies(corpus: FixtureStore) -> None:
    assert len(corpus.list_publishers()) == 6
    assert len(corpus.list_source_documents()) == 10
    assert len(corpus.list_events()) == 5
    assert len(corpus.list_corrections()) == 1


def test_the_registry_is_the_six_fixture_world_publishers(corpus: FixtureStore) -> None:
    assert {p["name"]: p["reliability_tier"] for p in corpus.list_publishers()} == (
        EXPECTED_PUBLISHERS
    )


def test_the_corpus_contains_the_required_evidence_shapes(corpus: FixtureStore) -> None:
    """Guide §35.3: the corpus has to contain the cases the ruleset turns on.

    R1 needs an ``official_primary``, R3 needs ``direct_evidence``, and a tier-D aggregator
    is the case that must *not* count toward either.
    """
    by_type: dict[str, list[str]] = {}
    for document in corpus.list_source_documents():
        by_type.setdefault(document["source_type"], []).append(document["id"])
    assert len(by_type["official_primary"]) == 1
    assert len(by_type["direct_evidence"]) == 1
    aggregators = [
        d
        for d in corpus.list_source_documents()
        if d["source_type"] == "aggregation" and d["reliability_tier"] == "D"
    ]
    assert len(aggregators) == 1


def test_the_syndicated_pair_is_one_story_from_two_publishers(
    corpus: FixtureStore,
) -> None:
    """Two documents, two separately-owned outlets, one independence group.

    Different raw bytes -- they are not identical files -- but the same normalized
    fingerprint, because the copy differs only in typography. This pair is the reason
    ``independent_source_count`` cannot be ``len(sources)`` (README line 416).
    """
    documents = corpus.list_source_documents()
    by_hash: dict[str, list[dict[str, Any]]] = {}
    for document in documents:
        by_hash.setdefault(document["normalized_text_hash"], []).append(document)
    duplicated = [group for group in by_hash.values() if len(group) > 1]

    assert len(duplicated) == 1, "expected exactly one near-duplicate pair"
    wire, copy = sorted(duplicated[0], key=lambda d: d["id"])
    assert wire["publisher_id"] != copy["publisher_id"]
    assert wire["independence_group"] == copy["independence_group"] == "meridian-wire-service"
    assert wire["content_hash"] != copy["content_hash"]


def test_the_syndicated_publisher_keeps_its_own_registry_group(
    corpus: FixtureStore,
) -> None:
    """Independence is a property of the document, not only of the publisher.

    Continental News Syndicate has its own independence group in the registry; the one
    document of theirs that is wire copy carries the wire's group instead. Collapsing the
    two would either merge every CNS story into the wire, or let syndicated copy count as
    independent -- both wrong.
    """
    publishers = {p["id"]: p for p in corpus.list_publishers()}
    syndicated = [
        d
        for d in corpus.list_source_documents()
        if d["publisher_name"] == "Continental News Syndicate"
    ]
    assert len(syndicated) == 1
    document = syndicated[0]
    assert publishers[document["publisher_id"]]["independence_group"] == (
        "continental-news-syndicate"
    )
    assert document["independence_group"] == "meridian-wire-service"


def test_independence_count_is_lower_than_the_source_count_somewhere(
    corpus: FixtureStore,
) -> None:
    """If it never diverged, the corpus would not prove the count is derived at all."""
    diverging = [
        e
        for e in corpus.list_events()
        if e["independent_source_count"] < len(e["sources"])
    ]
    assert diverging, "no event where independence is narrower than the source list"
    # Widest gap, ties broken by id so the choice cannot depend on iteration order.
    widest = max(
        diverging, key=lambda e: (len(e["sources"]) - e["independent_source_count"], e["id"])
    )
    assert len(widest["sources"]) == 5
    assert widest["independent_source_count"] == 2


def test_a_source_contradicts_another_on_a_quantity(corpus: FixtureStore) -> None:
    """Contradiction is a first-class value, not the absence of support (ADR-0010)."""
    contradictions = [
        (event["id"], claim["id"], edge["source_id"])
        for event in corpus.list_events()
        for claim in event["claims"]
        for edge in claim["evidence"]
        if edge["stance"] == "contradicts" and claim["claim_type"] == "quantity"
    ]
    assert contradictions


def test_a_contradicted_claim_is_kept_non_core(corpus: FixtureStore) -> None:
    """A peripheral disagreement must not hold an event out of confirmation.

    That is what ``core`` is for (BUILD_PLAN §2.7): the exporter-count disagreement is
    recorded in full while the licensing event still reaches ``confirmed`` on its core
    claims.

    Contradicted claims are found by their ``contradicts`` edge rather than by
    ``status == "disputed"``. The edge is the fact; the status is a derived label, and
    ``disputed`` is reserved for the narrower case where *both* sides independently satisfy
    a rule (METHODOLOGY §7). Selecting on the label would have made this test silently stop
    examining anything the moment that derivation was corrected -- which is exactly what
    happened, and is the failure mode worth designing out: a test whose subject can become
    the empty set still passes every assertion in its loop.
    """
    contradicted = [
        (event, claim)
        for event in corpus.list_events()
        for claim in event["claims"]
        if any(edge["stance"] == "contradicts" for edge in claim["evidence"])
    ]
    assert contradicted, "the corpus must exercise at least one contradicted claim"
    for event, claim in contradicted:
        # Both sides survive: a contradiction never deletes the supporting edges.
        assert any(edge["stance"] == "supports" for edge in claim["evidence"])
        if not claim["core"]:
            assert event["status"] != "disputed", (
                f"{event['id']}: a non-core disagreement pushed the event to disputed"
            )


# -- fixture safety ----------------------------------------------------------------------


def test_every_record_is_labelled_fixture(corpus: FixtureStore) -> None:
    records = [
        *corpus.list_events(),
        *corpus.list_source_documents(),
        *corpus.list_corrections(),
    ]
    assert records
    assert all(r["data_status"] == "fixture" for r in records)


def test_every_url_is_on_a_reserved_example_domain(fixture_dir: Path) -> None:
    offenders = []
    for path in sorted(fixture_dir.rglob("*.json")):
        for key, value in _strings(_read(path)):
            if not value.startswith(("http://", "https://")):
                continue
            host = value.split("://", 1)[1].split("/", 1)[0].split(":")[0]
            if not host.endswith(RESERVED_TLD):
                offenders.append(f"{path.name}:{key}={value}")
    assert offenders == []


def test_every_country_code_is_user_assigned(corpus: FixtureStore) -> None:
    codes = {
        location.split("-")[0]
        for event in corpus.list_events()
        for location in event["locations"]
    }
    codes |= {p["country"] for p in corpus.list_publishers()}
    assert codes <= FICTIONAL_COUNTRIES


def test_no_source_text_is_stored_anywhere(fixture_dir: Path) -> None:
    """Fingerprints are public, retrieved text is not (ADR-0013).

    A ``body``/``text``/``content`` field on a source document would mean the corpus is
    republishing what it fetched. Claims carry ``text`` -- those are original assertions,
    not retrieved copy -- so only the document records are checked.
    """
    documents = FixtureStore.from_directory(fixture_dir).list_source_documents()
    forbidden = {"body", "content", "full_text", "raw_text", "text"}
    for document in documents:
        assert not (forbidden & set(document)), document["id"]


#: Timestamps describing *when something happened in the world*. Every one must precede the
#: pinned build time, or the golden build's freshness and window arithmetic is being asked
#: about the future: ``ActiveWindow.contains`` and ``freshness_at`` both clamp a negative
#: age, so a single content timestamp past the build time silently pins an event's freshness
#: at 1.0 and moves it up every ranking.
_CONTENT_TIMESTAMPS = frozenset(
    {"first_seen", "last_updated", "last_evaluated", "retrieved_at", "last_policy_review"}
)

#: Timestamps recording *when the ledger published something*. These are allowed past the
#: pinned build time, because scenarios 09 and 10 publish three days later -- a window exit
#: cannot be demonstrated without elapsed time -- but they may never run past the end of the
#: timeline, which is what keeps a stray far-future date out of the corpus.
_PUBLICATION_TIMESTAMPS = frozenset({"published_at", "generated_at"})


def test_every_content_timestamp_is_before_the_pinned_build_time(
    fixture_dir: Path, build_time: str
) -> None:
    """The invariant the golden build depends on: nothing in the corpus happens after it."""
    paths = sorted(fixture_dir.rglob("*.json"))
    assert paths, "no fixture files found -- this test would pass without checking anything"
    checked = 0
    for path in paths:
        for key, value in _strings(_read(path)):
            if key in _CONTENT_TIMESTAMPS:
                assert parse_ts(value) <= parse_ts(build_time), f"{path.name}:{key}={value}"
                checked += 1
    # The subtlest of the three ways this loop can be vacuous: files exist and parse, but the
    # key set no longer matches any field the corpus actually carries, so the assert is never
    # reached. Renaming a timestamp field would silently retire this test without it.
    assert checked, "no timestamp field was examined -- the key set has drifted from the corpus"


def test_no_publication_timestamp_runs_past_the_end_of_the_timeline(
    fixture_dir: Path, timeline: ScenarioTimeline
) -> None:
    """The companion bound, for the stamps that are allowed past the build time.

    Steps 09 and 10 publish after the pinned build time on purpose. That is not licence for
    an arbitrary date: the last scenario step is the end of the corpus's history, and
    anything stamped later than it belongs to no batch.
    """
    end = parse_ts(timeline.steps[-1].published_at)
    checked = 0
    for path in sorted(fixture_dir.rglob("*.json")):
        for key, value in _strings(_read(path)):
            if key in _PUBLICATION_TIMESTAMPS:
                assert parse_ts(value) <= end, f"{path.name}:{key}={value}"
                checked += 1
    assert checked, "no publication timestamp was examined -- the key set has drifted"


def test_the_timeline_spans_the_window_it_has_to_demonstrate(
    timeline: ScenarioTimeline, build_time: str
) -> None:
    """Steps 1-8 sit inside one day; steps 9-10 sit past the 72-hour window.

    Both halves are load-bearing. The first keeps the whole corpus inside the active window
    at the pinned build time, which is what makes the golden build a full-feed build. The
    second is the only way to produce a ``removed``: no arrangement of events on a single
    afternoon can eject one, because ejection is a function of elapsed time.
    """
    early, late = timeline.steps[:8], timeline.steps[8:]
    assert all(s.published_at.startswith("2026-07-19T") for s in early)
    assert [s.name for s in late] == ["removed", "metadata_only"]

    recent_hours = 72
    for step in late:
        elapsed = (parse_ts(step.published_at) - parse_ts(build_time)).total_seconds() / 3600
        assert elapsed > recent_hours - 24, (
            f"{step.filename} publishes {elapsed}h after the build time, which is not far "
            f"enough past the {recent_hours}-hour window to eject anything"
        )


# -- the ten scenarios -------------------------------------------------------------------


def test_the_ten_scenarios_are_present_and_ordered(timeline: ScenarioTimeline) -> None:
    assert tuple(s.name for s in timeline.steps) == SCENARIO_NAMES
    assert [s.step for s in timeline.steps] == list(range(1, len(SCENARIO_NAMES) + 1))


def test_scenario_01_adds_an_event_as_a_signal(timeline: ScenarioTimeline) -> None:
    step = timeline.steps[0]
    assert list(step.expected_change_types.values()) == ["added"]
    (event,) = step.events
    assert event["status"] == "signal"
    assert event["version"] == 1
    assert timeline.state_at(1).list_events() == [event]


def test_scenario_02_leaves_the_core_claims_unverified(timeline: ScenarioTimeline) -> None:
    advisory = _find(timeline.steps[1].events, timeline.steps[0].events[0]["id"])
    assert advisory["status"] == "developing"
    assert all(c["status"] != "verified" for c in advisory["claims"] if c["core"])
    assert len(advisory["sources"]) > len(timeline.steps[0].events[0]["sources"])


def test_scenario_03_confirms_on_two_independent_tier_a_or_b_sources(
    timeline: ScenarioTimeline,
) -> None:
    """Rule R2, and only R2: no ``official_primary`` is attached yet, so R1 cannot fire."""
    advisory = timeline.steps[2].events[0]
    assert advisory["status"] == "confirmed"
    assert all(c["status"] == "verified" for c in advisory["claims"] if c["core"])
    assert "official_primary" not in {s["source_type"] for s in advisory["sources"]}
    qualifying = {
        s["independence_group"]
        for s in advisory["sources"]
        if s["reliability_tier"] in {"A", "B"}
    }
    assert len(qualifying) >= 2


def test_scenario_04_corrects_a_quantity_and_preserves_the_previous_value(
    timeline: ScenarioTimeline,
) -> None:
    step = timeline.steps[3]
    (correction,) = step.corrections
    assert correction["correction_type"] == "quantity"
    assert correction["previous_value"] != correction["corrected_value"]
    assert "43" in correction["previous_value"]
    assert "51" in correction["corrected_value"]
    assert correction["evidence_urls"]

    corrected_id = correction["event_id"]
    assert step.expected_change_types[corrected_id] == "corrected"
    claim = _find(_find(step.events, corrected_id)["claims"], correction["claim_id"])
    assert claim["text"] == correction["corrected_value"]
    previous = _find(
        _find(timeline.steps[1].events, corrected_id)["claims"], correction["claim_id"]
    )
    assert previous["text"] == correction["previous_value"]


def test_a_correction_carries_the_bang_symbol(timeline: ScenarioTimeline) -> None:
    """``corrected`` and ``retracted`` are the two ``!`` change types (BUILD_PLAN §2.5)."""
    bang = {
        change
        for step in timeline.steps
        for change in step.expected_change_types.values()
        if change in {"corrected", "retracted"}
    }
    assert bang == {"corrected", "retracted"}


def test_scenario_05_retracts_without_deleting(timeline: ScenarioTimeline) -> None:
    step = timeline.steps[4]
    (advisory,) = step.events
    assert step.expected_change_types[advisory["id"]] == "retracted"
    assert advisory["status"] == "retracted"
    assert advisory["resolution_note"]
    assert advisory["confidence"] == 0.0
    assert all(c["status"] == "retracted" for c in advisory["claims"] if c["core"])
    # The file stays and so does the evidence: history over overwrite (ADR-0008).
    assert advisory["sources"]
    assert timeline.state_at(5).get_event(advisory["id"])["status"] == "retracted"


def test_scenario_06_merges_and_the_independence_count_does_not_move(
    timeline: ScenarioTimeline,
) -> None:
    step = timeline.steps[5]
    winner = next(e for e in step.events if e["merged_from"])
    loser = next(e for e in step.events if e["superseded_by"])
    assert step.expected_change_types[winner["id"]] == "merged"
    assert step.expected_change_types[loser["id"]] == "superseded"
    assert winner["merged_from"] == [loser["id"]]
    assert loser["superseded_by"] == winner["id"]

    before = _find(timeline.steps[3].events, winner["id"])
    assert len(winner["sources"]) > len(before["sources"])
    assert winner["independent_source_count"] == before["independent_source_count"] + 1, (
        "the merge absorbed a syndicated copy plus one genuinely independent report; "
        "only the independent one may raise the count"
    )


def test_scenario_07_splits_into_two_new_events(timeline: ScenarioTimeline) -> None:
    step = timeline.steps[6]
    parent = next(e for e in step.events if e["split_into"])
    children = [e for e in step.events if e["id"] != parent["id"]]
    assert step.expected_change_types[parent["id"]] == "split"
    assert len(children) == 2
    assert sorted(parent["split_into"]) == sorted(c["id"] for c in children)
    for child in children:
        assert step.expected_change_types[child["id"]] == "added"
        assert child["version"] == 1
        # first_seen is the split, not the parent's birth: it decides the file path, and a
        # child filed under the parent's hour would claim a history it does not have.
        assert child["first_seen"] == step.published_at
    assert parent["id"] not in [c["id"] for c in children]
    assert timeline.state_at(6).list_events() != timeline.state_at(7).list_events()


def test_scenario_08_moves_importance_and_nothing_else_material(
    timeline: ScenarioTimeline,
) -> None:
    step = timeline.steps[7]
    (after,) = step.events
    assert step.expected_change_types[after["id"]] == "rank_changed"
    before = _find(timeline.steps[6].events, after["id"])

    assert abs(after["importance"] - before["importance"]) >= 0.01
    for field in ("claims", "sources", "headline", "summary", "status", "topics",
                  "locations", "entities", "independent_source_count", "confidence"):
        assert after[field] == before[field], field
    assert after["version"] == before["version"] + 1


def test_scenario_09_removes_from_the_window_without_touching_an_event(
    timeline: ScenarioTimeline,
) -> None:
    """The step writes nothing and still has to be published.

    ``removed`` is a statement about the window, not about the events, so a step that
    declares one must write no event state at all -- and must still declare a non-empty
    ``removed``, or it is a batch with no content that would refuse to commit.
    """
    step = timeline.steps[8]
    assert step.name == "removed"
    assert step.events == (), "a window exit must not rewrite event state"
    assert step.corrections == ()
    assert step.expected_change_types == {}, (
        "removed is not a ChangeType; declaring one here would put a window exit into the "
        "enum the commit symbols project from"
    )
    assert len(step.removed) == 4

    # Every removed event was in the ledger before this step, and none of them is the one
    # the 14-day extension keeps.
    before = timeline.state_at(8)
    survivors = {str(e["id"]) for e in before.list_events()} - set(step.removed)
    assert len(survivors) == 1
    (survivor,) = survivors
    assert before.get_event(survivor)["status"] == "developing", (
        "the event that stays must be the unsettled one -- that asymmetry is the rule the "
        "step demonstrates"
    )
    for event_id in step.removed:
        assert before.get_event(event_id)["status"] != "developing"

    # The store is unchanged across the step: the events are still there, still readable,
    # at the same versions. Only the feed stopped listing them.
    assert timeline.state_at(9).list_events() == before.list_events()


def test_scenario_10_changes_only_metadata(timeline: ScenarioTimeline) -> None:
    """A slug rewrite: published bytes, no material change, no commit symbol."""
    step = timeline.steps[9]
    assert step.name == "metadata_only"
    (after,) = step.events
    assert step.expected_change_types[after["id"]] == "metadata_only"
    assert step.removed == ()

    before = timeline.state_at(9).get_event(after["id"])
    assert after["slug"] != before["slug"], "the step must actually rewrite the slug"
    assert after["version"] == before["version"] + 1
    for field in ("claims", "sources", "headline", "summary", "status", "topics",
                  "locations", "entities", "independent_source_count", "confidence",
                  "importance", "ranking_hints"):
        assert after[field] == before[field], field

    # The one that would be easy to get wrong: a metadata edit must not restate when the
    # story was last updated, or it buys itself freshness it did not earn.
    assert after["last_updated"] == before["last_updated"]


# -- consistency -------------------------------------------------------------------------


def test_the_timeline_ends_at_the_base_corpus(
    timeline: ScenarioTimeline, corpus: FixtureStore
) -> None:
    """``fixtures/events/`` is the state the replay reaches, not a separate authoring.

    Two files that are supposed to agree and are written by hand eventually do not.
    """
    assert timeline.final_state().list_events() == corpus.list_events()
    assert timeline.final_state().list_corrections() == corpus.list_corrections()


def test_every_event_cross_reference_resolves(corpus: FixtureStore) -> None:
    known = {e["id"] for e in corpus.list_events()}
    for event in corpus.list_events():
        for field in ("supersedes", "superseded_by"):
            if event.get(field) is not None:
                assert event[field] in known, f"{event['id']}.{field}"
        for field in ("merged_from", "split_into"):
            for reference in event.get(field, []):
                assert reference in known, f"{event['id']}.{field}"


def test_loading_the_corpus_twice_gives_identical_results(fixture_dir: Path) -> None:
    first = FixtureStore.from_directory(fixture_dir)
    second = FixtureStore.from_directory(fixture_dir)
    assert first.list_events() == second.list_events()
    assert first.list_source_documents() == second.list_source_documents()
    assert first.list_publishers() == second.list_publishers()


def test_regenerating_the_corpus_is_byte_identical(fixture_dir: Path) -> None:
    """The Phase 1 gate, applied to the corpus itself (guide §16.2).

    If the generator is not deterministic then nothing built from its output can be, and
    the failure would surface as an unexplainable golden diff rather than here.
    """
    builder = _load_builder(fixture_dir / "build_corpus.py")
    for relative, payload in builder.build().items():
        path = fixture_dir / relative
        assert path.is_file(), relative
        assert canonical_json(payload) == path.read_text(encoding="utf-8"), relative


def test_the_generator_emits_every_file_on_disk(fixture_dir: Path) -> None:
    builder = _load_builder(fixture_dir / "build_corpus.py")
    generated = {str(p) for p in builder.build()}
    on_disk = {str(p.relative_to(fixture_dir)) for p in fixture_dir.rglob("*.json")}
    assert on_disk == generated


# -- helpers -----------------------------------------------------------------------------


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _find(records: Any, record_id: str) -> dict[str, Any]:
    for record in records:
        if record["id"] == record_id:
            return record
    raise AssertionError(f"{record_id} not found")


def _load_builder(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("gitnews_fixture_builder", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
