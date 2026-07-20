"""ranking -> published rankings artifacts (guide §23.2).

Two packages can build ``rankings/global.json``. :func:`gitnews.ranking.build_ranking`
assembles the document directly; :func:`gitnews.publisher.render_rankings` assembles it from
a :class:`~gitnews.publisher.render.RankingPlan` the caller filled in. The layering is
deliberate -- the publisher must not import ranking -- but it means the repository carries
two implementations of one published contract, and the only thing standing between that and
two disagreeing feeds is this file.

``ranking.schema.json``: *"A consumer can recompute every rank_score in it from the events
alone."* Every test here is a form of that sentence.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from gitnews.core import score
from gitnews.publisher import rank_score_for
from gitnews.ranking import (
    COMPONENT_NAMES,
    PROFILE_NAMES,
    build_ranking,
    freshness,
    rank_score,
    select_for_profile,
    weights_for,
)

from .ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    init_repo,
    publish_state,
)


@pytest.fixture
def published(tmp_path: Path) -> Path:
    repo = init_repo(tmp_path / "ledger")
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    return repo


def ranking(repo: Path, profile: str) -> dict:
    return json.loads((repo / f"rankings/{profile}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_published_ranking_equals_the_ranking_modules_own_answer(
    published: Path, profile: str
) -> None:
    """The publisher's file and ``build_ranking`` must be the same document.

    This is the test that keeps the two implementations honest. It compares the whole
    document -- entries, order, ranks, weights, components -- not a summary, because a
    summary comparison passes for every disagreement it does not happen to sample.
    """
    expected = build_ranking(
        corpus_store().list_events(), profile, GOLDEN_BUILD_TIME, GOLDEN_BUILD_ID
    )
    assert ranking(published, profile) == expected


def test_the_two_rank_score_implementations_agree() -> None:
    """``publisher.rank_score_for`` and ``ranking.rank_score`` over the whole score grid.

    Both compute ``clamp(importance * (0.6 + 0.4 * freshness))`` from published, quantized
    inputs, so they must agree on every pair a ranking file can contain. They did not: in
    IEEE-754 the product of two three-decimal numbers lands a hair off an exact tie and
    rounds half-to-even the other way. Sampled across the grid rather than exhaustively so
    the test stays fast while still covering the small-importance region where the
    disagreements clustered.
    """
    mismatches = [
        (i / 1000, f / 1000)
        for i in range(0, 1001, 1)
        for f in range(0, 1001, 125)
        if rank_score_for(i / 1000, f / 1000) != rank_score(i / 1000, f / 1000)
    ]
    assert not mismatches, f"{len(mismatches)} disagreements, first: {mismatches[:5]}"


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_membership_follows_the_published_rule(published: Path, profile: str) -> None:
    """Retracted and dismissed events are absent; topic files hold only tagged events.

    RANKING.md §8. A withdrawn story in a ranking is worse than a missing one: the feed's
    purpose is what currently matters, and the record says this one no longer does.
    """
    events = corpus_store().list_events()
    listed = [entry["event_id"] for entry in ranking(published, profile)["entries"]]
    expected = {str(e["id"]) for e in select_for_profile(events, profile)}
    assert set(listed) == expected

    by_id = {str(e["id"]): e for e in events}
    for event_id in listed:
        event = by_id[event_id]
        assert event["status"] not in ("retracted", "dismissed")
        if profile != "global":
            assert profile in event["topics"]


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_every_entry_publishes_all_thirteen_components(
    published: Path, profile: str
) -> None:
    """A breakdown with a row missing does not sum to anything (README line 501)."""
    for entry in ranking(published, profile)["entries"]:
        assert tuple(sorted(entry["components"])) == COMPONENT_NAMES


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_a_consumer_can_recompute_every_rank_score(published: Path, profile: str) -> None:
    """The file's three published quantities must be consistent with each other."""
    events = {str(e["id"]): e for e in corpus_store().list_events()}
    for entry in ranking(published, profile)["entries"]:
        event = events[entry["event_id"]]
        assert entry["freshness"] == freshness(
            str(event["last_updated"]), GOLDEN_BUILD_TIME
        )
        assert entry["rank_score"] == rank_score(entry["importance"], entry["freshness"])


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_components_and_weights_reconstruct_the_published_importance(
    published: Path, profile: str
) -> None:
    """Thirteen published rows sum to importance, within the rounding residual.

    Each row is rounded once and the total is rounded once, so the two cannot be equal in
    general. The bound is ``13 x 0.0005``, derived rather than guessed -- widening it to
    make a failure go away would be widening it past the point where it detects a wrong
    weight table.
    """
    document = ranking(published, profile)
    assert document["weights"] == {
        name: score(value) for name, value in weights_for(profile).items()
    }
    for entry in document["entries"]:
        rows = sum(Decimal(str(v)) for v in entry["components"].values())
        assert abs(rows - Decimal(str(entry["importance"]))) <= Decimal("0.0065")


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_entries_are_in_the_declared_total_order(published: Path, profile: str) -> None:
    """``rank_score`` desc, ``last_updated`` desc, ``event_id`` asc (DATA_MODEL §20)."""
    events = {str(e["id"]): e for e in corpus_store().list_events()}
    entries = ranking(published, profile)["entries"]
    keys = [
        (-entry["rank_score"], str(events[entry["event_id"]]["last_updated"]), entry["event_id"])
        for entry in entries
    ]
    ordered = sorted(keys, key=lambda k: (k[0], [-ord(c) for c in k[1]], k[2]))
    assert keys == ordered
    assert [entry["rank"] for entry in entries] == list(range(1, len(entries) + 1))


def test_a_topic_ranking_does_not_republish_the_global_importance(
    published: Path,
) -> None:
    """Nine weightings cannot share one stored number.

    The event file stores importance under ``global``. A topic file that copied it would
    print weights and components that do not multiply out to the score beside them -- the
    exact opacity ``No opaque ranking state`` (README line 77) rules out.
    """
    stored = {str(e["id"]): score(e["importance"]) for e in corpus_store().list_events()}
    differences = 0
    for profile in PROFILE_NAMES:
        if profile == "global":
            continue
        for entry in ranking(published, profile)["entries"]:
            if entry["importance"] != stored[entry["event_id"]]:
                differences += 1
    assert differences > 0, (
        "no topic ranking differed from the stored global importance; either the profiles "
        "are identical or the publisher is republishing the stored value"
    )


def test_global_ranking_importance_equals_the_stored_event_importance(
    published: Path,
) -> None:
    """``global`` is the weighting the event file was scored under, so these must match.

    The complement of the previous test. If they ever diverge, either the corpus stopped
    being scored under the global profile or the weights moved without the events being
    rescored -- and the event feed and the global ranking would then order differently.
    """
    stored = {str(e["id"]): score(e["importance"]) for e in corpus_store().list_events()}
    for entry in ranking(published, "global")["entries"]:
        assert entry["importance"] == stored[entry["event_id"]]


def test_feed_order_and_global_ranking_agree(published: Path) -> None:
    """``latest.json`` and ``rankings/global.json`` rank the same events the same way.

    They are produced by different functions from the same numbers. A reader who trusted
    the top of ``latest.md`` and an agent that trusted the top of ``rankings/global.json``
    must not be looking at two different lead stories.
    """
    feed = [
        summary["id"]
        for summary in json.loads(
            (published / "latest.json").read_text(encoding="utf-8")
        )["events"]
    ]
    ranked = [entry["event_id"] for entry in ranking(published, "global")["entries"]]
    # The feed is wider: it keeps retracted and dismissed events, which no ranking lists.
    assert [event_id for event_id in feed if event_id in set(ranked)] == ranked
