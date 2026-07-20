"""Ranking artifacts: schema conformance, total ordering, and independence from input order.

The property that matters most here is the last one. BUILD_PLAN 2.3 forbids any array being
emitted in insertion order, and the Phase 1 exit gate is a byte-identical rebuild -- so the ranked
output has to be a function of the event set, not of the sequence it arrived in. That is asserted
exhaustively over every permutation of a five-event corpus rather than by spot check.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

import pytest

from gitnews.core import InvalidTimestamp
from gitnews.ranking.profiles import PROFILE_NAMES
from gitnews.ranking.rank import (
    RANKING_FILES,
    build_all_rankings,
    build_ranking,
    event_path,
    rank_events,
    ranking_path,
    select_for_profile,
)
from gitnews.schemas import load_schema, validate_or_raise

BUILD_TIME = "2026-07-19T19:00:00Z"
BUILD_ID = "bld_01K0A2Z6RMTH7N4J9W8G5A2M8X"

# Hand-assigned ULIDs, differing only in the final character, so golden ordering stays stable and
# the id tiebreak is easy to reason about (BUILD_PLAN 2.1). Ascending in the order listed.
IDS = [f"evt_01K0A2Z6RMTH7N4J9W8G5A2M1{c}" for c in "PQRSTV"]


def make_event(
    event_id: str,
    *,
    hint: float = 0.5,
    confidence: float = 0.9,
    topics: list[str] | None = None,
    status: str = "confirmed",
    first_seen: str = "2026-07-19T17:00:00Z",
    last_updated: str = "2026-07-19T18:00:00Z",
) -> dict[str, Any]:
    """A ranking-complete event. Only the fields a ranking entry reads are populated."""
    return {
        "id": event_id,
        "version": 1,
        "headline": f"Kestrel Port Authority bulletin {event_id[-4:]}",
        "status": status,
        "confidence": confidence,
        "first_seen": first_seen,
        "last_updated": last_updated,
        "topics": topics if topics is not None else ["world"],
        "locations": ["XC"],
        "entities": [],
        "claims": [],
        "sources": [
            {"id": "src_1", "source_type": "primary_reporting",
             "independence_group": "kestrel-chronicle"}
        ],
        "ranking_hints": {
            name: hint
            for name in (
                "affected_population", "economic_consequence", "escalation_potential",
                "geographic_scope", "institutional_consequence", "irreversibility",
                "novelty", "persistence", "policy_significance",
                "scientific_significance", "security_consequence",
            )
        },
    }


CORPUS = [
    make_event(IDS[0], hint=0.9, topics=["world", "security"]),
    make_event(IDS[1], hint=0.7, topics=["business"]),
    make_event(IDS[2], hint=0.5, topics=["science", "technology"]),
    make_event(IDS[3], hint=0.3, topics=["politics"]),
    make_event(IDS[4], hint=0.1, topics=["climate", "world"]),
]


# --------------------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------------------


def test_event_path_partitions_by_first_seen_to_the_hour() -> None:
    event = make_event(IDS[0], first_seen="2026-07-19T17:58:12Z",
                       last_updated="2026-07-20T04:00:00Z")
    assert event_path(event) == f"events/2026/07/19/17/{IDS[0]}.json"


def test_event_path_does_not_move_when_the_event_is_updated() -> None:
    """A moved file is a delete plus an add in a diff, misreporting an update as a removal."""
    early = make_event(IDS[0], first_seen="2026-07-19T17:00:00Z",
                       last_updated="2026-07-19T17:05:00Z")
    later = dict(early, last_updated="2026-07-25T09:00:00Z", version=9)
    assert event_path(early) == event_path(later)


def test_event_path_matches_the_published_pattern() -> None:
    """Checked against the ``EventPath`` regex in ``common.defs.json``, not a hand-copied one."""
    pattern = re.compile(load_schema("common.defs.json")["$defs"]["EventPath"]["pattern"])
    for event in CORPUS:
        assert pattern.match(event_path(event)), event_path(event)


def test_nine_ranking_files_one_per_profile() -> None:
    assert len(RANKING_FILES) == 9
    assert sorted(RANKING_FILES) == sorted(ranking_path(p) for p in PROFILE_NAMES)


# --------------------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------------------


def test_global_takes_every_event() -> None:
    assert len(select_for_profile(CORPUS, "global")) == len(CORPUS)


def test_topic_membership_is_by_tag_not_by_a_primary_topic() -> None:
    """One event may appear in several rankings at different positions (RANKING.md §8)."""
    world = {e["id"] for e in select_for_profile(CORPUS, "world")}
    assert world == {IDS[0], IDS[4]}
    assert {e["id"] for e in select_for_profile(CORPUS, "security")} == {IDS[0]}
    assert select_for_profile(CORPUS, "health") == []


@pytest.mark.parametrize("status", ["retracted", "dismissed"])
def test_terminal_withdrawn_events_are_excluded_from_views(status: str) -> None:
    """Excluded from a view, not deleted -- the event file and its history remain."""
    corpus = CORPUS + [make_event(IDS[5], status=status)]
    ranked = {entry["event_id"] for entry in rank_events(corpus, "global", BUILD_TIME)}
    assert IDS[5] not in ranked
    assert len(ranked) == len(CORPUS)


# --------------------------------------------------------------------------------------
# Ordering
# --------------------------------------------------------------------------------------


def test_entries_are_ordered_by_rank_score_descending() -> None:
    entries = rank_events(CORPUS, "global", BUILD_TIME)
    scores = [entry["rank_score"] for entry in entries]
    assert scores == sorted(scores, reverse=True)
    assert entries[0]["event_id"] == IDS[0]


def test_rank_is_one_based_and_dense() -> None:
    entries = rank_events(CORPUS, "global", BUILD_TIME)
    assert [entry["rank"] for entry in entries] == list(range(1, len(entries) + 1))


def test_ties_break_on_last_updated_descending_then_id_ascending() -> None:
    """Every event here scores identically, so only the tiebreaks decide the order."""
    tied = [
        make_event(IDS[0], last_updated="2026-07-19T18:00:00Z"),
        make_event(IDS[1], last_updated="2026-07-19T18:00:00Z"),
        make_event(IDS[2], last_updated="2026-07-19T18:30:00Z"),
    ]
    entries = rank_events(tied, "global", BUILD_TIME)
    # Newest first; the two simultaneous events fall back to id ascending.
    assert [entry["event_id"] for entry in entries] == [IDS[2], IDS[0], IDS[1]]


def test_ordering_is_independent_of_input_order() -> None:
    """Exhaustive over all 120 permutations of the corpus.

    A ranked view that depended on insertion order would break the byte-identical rebuild gate
    the moment the store iterated differently -- and would do it silently.
    """
    expected = rank_events(CORPUS, "global", BUILD_TIME)
    for permutation in itertools.permutations(CORPUS):
        assert rank_events(list(permutation), "global", BUILD_TIME) == expected


def test_ordering_is_a_total_order_even_when_every_score_ties() -> None:
    tied = [make_event(event_id) for event_id in IDS[:4]]
    expected = rank_events(tied, "global", BUILD_TIME)
    for permutation in itertools.permutations(tied):
        assert rank_events(list(permutation), "global", BUILD_TIME) == expected
    assert len({entry["rank"] for entry in expected}) == len(tied)


# --------------------------------------------------------------------------------------
# Entries and documents
# --------------------------------------------------------------------------------------


def test_entry_carries_no_last_updated_field() -> None:
    """It is a sort input only. Publishing it would put one fact in two places (ADR-0008)."""
    for entry in rank_events(CORPUS, "global", BUILD_TIME):
        assert "_last_updated" not in entry
        assert "last_updated" not in entry


def test_entry_rank_score_is_recomputable_from_its_own_published_numbers() -> None:
    """The verifiability promise in ``ranking.schema.json``, checked directly."""
    from gitnews.ranking.score import rank_score

    for entry in rank_events(CORPUS, "global", BUILD_TIME):
        assert entry["rank_score"] == rank_score(entry["importance"], entry["freshness"])


def test_entry_components_sum_to_its_own_importance() -> None:
    from gitnews.ranking.explain import PUBLISHED_TOTAL_TOLERANCE

    for entry in rank_events(CORPUS, "global", BUILD_TIME):
        total = sum(entry["components"].values())
        assert abs(total - entry["importance"]) <= PUBLISHED_TOTAL_TOLERANCE


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_ranking_document_validates_against_the_public_schema(profile: str) -> None:
    validate_or_raise(build_ranking(CORPUS, profile, BUILD_TIME, BUILD_ID), "ranking")


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_document_publishes_the_weights_it_actually_used(profile: str) -> None:
    """A ranking that referenced a mutable weights document would become unverifiable."""
    from gitnews.ranking.profiles import weights_for

    assert build_ranking(CORPUS, profile, BUILD_TIME, BUILD_ID)["weights"] == weights_for(profile)


def test_document_is_labelled_fixture_by_default() -> None:
    """BUILD_PLAN 2.10: synthetic data must never be mistakable for real news."""
    assert build_ranking(CORPUS, "global", BUILD_TIME, BUILD_ID)["data_status"] == "fixture"


def test_generated_at_is_the_supplied_build_time_not_a_clock() -> None:
    document = build_ranking(CORPUS, "global", BUILD_TIME, BUILD_ID)
    assert document["generated_at"] == BUILD_TIME


def test_build_time_is_required_and_validated() -> None:
    with pytest.raises(InvalidTimestamp):
        rank_events(CORPUS, "global", "")
    with pytest.raises(InvalidTimestamp):
        rank_events(CORPUS, "global", "2026-07-19 19:00:00")
    with pytest.raises(InvalidTimestamp):
        rank_events(CORPUS, "global", "2026-07-19T19:00:00.000Z")


def test_repeated_builds_from_one_corpus_are_identical() -> None:
    """The Phase 1 exit gate, at this module's scale."""
    first = build_ranking(CORPUS, "global", BUILD_TIME, BUILD_ID)
    second = build_ranking(list(reversed(CORPUS)), "global", BUILD_TIME, BUILD_ID)
    assert first == second


def test_all_nine_artifacts_are_emitted_including_empty_ones() -> None:
    """A topic file that vanished on a quiet day is indistinguishable from a failed publish."""
    artifacts = build_all_rankings(CORPUS, BUILD_TIME, BUILD_ID)
    assert sorted(artifacts) == sorted(RANKING_FILES)
    assert artifacts["rankings/health.json"]["entries"] == []
    for path, document in artifacts.items():
        validate_or_raise(document, "ranking")
        assert document["profile"] == path.removeprefix("rankings/").removesuffix(".json")


def test_a_topic_ranking_scores_under_its_own_profile() -> None:
    """Otherwise the file's weights, components and importance would contradict each other."""
    science_event = make_event(IDS[2], topics=["science"])
    science_event["ranking_hints"]["scientific_significance"] = 1.0
    science_event["ranking_hints"]["novelty"] = 1.0

    globally = rank_events([science_event], "global", BUILD_TIME)[0]
    in_science = rank_events([science_event], "science", BUILD_TIME)[0]
    assert in_science["importance"] > globally["importance"]


def test_freshness_decays_within_a_ranking_but_importance_does_not() -> None:
    """The ADR-0006 split, observed end to end."""
    stale = make_event(IDS[0], last_updated="2026-07-17T19:00:00Z")
    fresh = make_event(IDS[1], last_updated="2026-07-19T19:00:00Z")
    entries = {e["event_id"]: e for e in rank_events([stale, fresh], "global", BUILD_TIME)}
    assert entries[IDS[0]]["importance"] == entries[IDS[1]]["importance"]
    assert entries[IDS[0]]["freshness"] < entries[IDS[1]]["freshness"]
    assert entries[IDS[0]]["rank_score"] < entries[IDS[1]]["rank_score"]
