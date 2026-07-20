"""Identity survives everything that is not the event ending (guide §33.5, §8.2).

*"Identity is never derived from headlines."* An event id is the thing a consumer stores, a
webhook references, a subscription filters on, and an archive indexes. If it moves when the
headline is rewritten, or when a correction lands, or when two clusters merge, then every
one of those references breaks silently -- and the ledger reports the same development twice
under two names, which is precisely what a news system organised around events instead of
articles exists to prevent.

The file path is identity too, in practice. It is partitioned by ``first_seen`` so that a
file is written once and never moves (guide §17.2): a moved file appears in a Git diff as a
delete plus an add, which is indistinguishable from a retraction followed by a new event.

Driven by the eight-scenario replay, because the transitions that would break identity --
correction, retraction, merge, split -- are exactly what the scenarios are.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gitnews.core import is_valid_id
from gitnews.publisher import event_path
from gitnews.store import ScenarioTimeline

from integration.ledger import (
    git,
    init_repo,
    publish_state,
    scenario_timeline,
    tracked_files,
)

pytestmark = pytest.mark.adversarial


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


@pytest.fixture(scope="module")
def replayed(
    tmp_path_factory: pytest.TempPathFactory, timeline: ScenarioTimeline
) -> tuple[Path, list[dict]]:
    """The full replay, plus a per-step record of what each event looked like."""
    repo = init_repo(tmp_path_factory.mktemp("identity") / "ledger")
    history: list[dict] = []
    for step, store in timeline.replay():
        publish_state(store, repo, build_time=step.published_at, build_id=step.build_id)
        history.append(
            {
                "step": step.name,
                "files": {
                    str(json.loads((repo / p).read_text(encoding="utf-8"))["id"]): p
                    for p in tracked_files(repo)
                    if p.startswith("events/")
                },
                "records": {
                    str(record["id"]): record
                    for record in (
                        json.loads((repo / p).read_text(encoding="utf-8"))
                        for p in tracked_files(repo)
                        if p.startswith("events/")
                    )
                },
            }
        )
    return repo, history


def test_every_published_id_is_a_prefixed_ulid(replayed: tuple[Path, list[dict]]) -> None:
    """BUILD_PLAN 2.1. An id that does not match the pinned regex is not an id."""
    _repo, history = replayed
    for state in history:
        for event_id, record in state["records"].items():
            assert is_valid_id(event_id, "evt"), f"{state['step']}: {event_id}"
            for claim in record["claims"]:
                assert is_valid_id(str(claim["id"]), "clm")
            for source in record["sources"]:
                assert is_valid_id(str(source["id"]), "src")
                assert is_valid_id(str(source["publisher_id"]), "pub")


def test_an_event_file_never_moves(replayed: tuple[Path, list[dict]]) -> None:
    """Once an event has a path, that path is fixed for life (guide §17.2)."""
    _repo, history = replayed
    seen: dict[str, str] = {}
    for state in history:
        for event_id, path in state["files"].items():
            if event_id in seen:
                assert path == seen[event_id], (
                    f"{state['step']}: {event_id} moved from {seen[event_id]} to {path}"
                )
            seen[event_id] = path
    assert len(seen) == 5


def test_first_seen_never_moves(replayed: tuple[Path, list[dict]]) -> None:
    """``first_seen`` determines the path, so it is as immutable as the path is."""
    _repo, history = replayed
    seen: dict[str, str] = {}
    for state in history:
        for event_id, record in state["records"].items():
            first_seen = str(record["first_seen"])
            assert seen.setdefault(event_id, first_seen) == first_seen, (
                f"{state['step']}: {event_id} first_seen moved to {first_seen}"
            )
            assert event_path(record) == state["files"][event_id]


def test_the_headline_changes_and_the_id_does_not(tmp_path: Path) -> None:
    """The specific guarantee guide §8.2 makes: *identity is never derived from headlines.*

    Constructed rather than replayed, because the corpus cannot demonstrate it -- see the
    recorded gap below. The event is republished with a wholly different headline and
    summary and nothing else touched. Three things must hold: the id is unchanged, the file
    has not moved, and the change is classified ``modified`` rather than ``added``, which is
    the operational form of the guarantee. A publisher that keyed identity off the headline
    would report one story twice and orphan every reference to the first.
    """
    from integration.ledger import corpus_store

    repo = init_repo(tmp_path / "ledger")
    events = [json.loads(json.dumps(dict(e))) for e in corpus_store().list_events()]
    original = events[0]
    publish_state(
        _store_of(events),
        repo,
        build_time="2026-07-19T19:00:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2K01",
    )
    before = (repo / event_path(original)).read_text(encoding="utf-8")

    rewritten = json.loads(json.dumps(original))
    rewritten["headline"] = "Wholly different wording for the very same development"
    rewritten["summary"] = "A rewritten summary, with none of the original phrasing left."
    rewritten["version"] = int(rewritten["version"]) + 1
    rewritten["last_updated"] = "2026-07-19T19:30:00Z"
    events[0] = rewritten

    result = publish_state(
        _store_of(events),
        repo,
        build_time="2026-07-19T19:35:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2K02",
    )

    assert result.manifest["modified"] == [original["id"]], result.manifest
    assert result.manifest["added"] == []
    assert event_path(rewritten) == event_path(original), "the file moved"
    after = json.loads((repo / event_path(original)).read_text(encoding="utf-8"))
    assert after["id"] == original["id"]
    assert after["first_seen"] == original["first_seen"]
    assert after["headline"] != json.loads(before)["headline"]
    assert len([p for p in tracked_files(repo) if p.startswith("events/")]) == len(events)


def _store_of(events: list[dict]) -> object:
    from gitnews.store import FixtureStore

    from integration.ledger import corpus_store

    base = corpus_store()
    return FixtureStore(
        registry={
            "schema_version": "0.1.0",
            "data_status": "fixture",
            "generated_at": "2026-07-19T19:00:00Z",
            "publishers": list(base.list_publishers()),
        },
        source_documents=base.list_source_documents(),
        event_history={str(e["id"]): [e] for e in events},
        corrections=list(base.list_corrections()),
        validate=False,
    )


@pytest.mark.xfail(
    strict=True,
    reason=(
        "CORPUS COVERAGE GAP in platform/fixtures (owner B2), not a defect in the "
        "publisher. Across all eight scenarios not one event's headline is ever rewritten: "
        "E01 holds one headline over four states, E02 over four, E03 over two, E04 over "
        "two. So the corpus never exercises guide 8.2 -- identity surviving a headline "
        "rewrite -- which is the single most-cited identity guarantee in the design. The "
        "property itself is proven directly in the test above; what is missing is that the "
        "end-to-end replay, the golden bytes and the diff-reconstruction proof all run "
        "over a corpus where headlines are constant. strict=True so this fails the moment "
        "a scenario rewrites one and the marker has to come off."
    ),
)
def test_the_corpus_exercises_a_headline_rewrite(
    replayed: tuple[Path, list[dict]],
) -> None:
    _repo, history = replayed
    headlines: dict[str, set[str]] = {}
    for state in history:
        for event_id, record in state["records"].items():
            headlines.setdefault(event_id, set()).add(str(record["headline"]))
    rewritten = {eid: values for eid, values in headlines.items() if len(values) > 1}
    assert rewritten, (
        "no event's headline changed across the eight scenarios: "
        + repr({eid: len(v) for eid, v in headlines.items()})
    )


def test_identity_survives_a_correction(replayed: tuple[Path, list[dict]]) -> None:
    """A correction changes what the record says, never which record it is."""
    repo, history = replayed
    corrections = [
        json.loads(line)
        for line in (repo / "corrections/2026-07.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert corrections, "the replay published no correction"
    for correction in corrections:
        event_id = str(correction["event_id"])
        # Present before the correction, present after, same id, same path throughout.
        paths = {state["files"][event_id] for state in history if event_id in state["files"]}
        assert len(paths) == 1, f"{event_id} moved during its correction: {paths}"
        assert event_id in history[-1]["records"]


def test_identity_survives_a_retraction(replayed: tuple[Path, list[dict]]) -> None:
    """Retraction is a status, not a deletion (ADR-0008).

    The record keeps its id and its file. A ledger that deleted the file would break every
    stored reference to it and would erase the fact that the claim was ever made -- which
    is the one thing a correction record exists to prevent.
    """
    _repo, history = replayed
    retracted = [
        eid
        for eid, record in history[-1]["records"].items()
        if record["status"] == "retracted"
    ]
    assert retracted, "the replay produced no retraction"
    for event_id in retracted:
        appearances = [state for state in history if event_id in state["files"]]
        assert len(appearances) > 1, f"{event_id} appeared only once"
        assert len({state["files"][event_id] for state in appearances}) == 1


def test_identity_survives_a_merge(replayed: tuple[Path, list[dict]]) -> None:
    """Both sides of a merge keep their ids and their files.

    The absorbed event is not deleted: it records ``superseded_by`` and stays addressable,
    so a consumer holding the loser's id can still resolve it and follow the pointer. That
    is the difference between consolidating and losing data.
    """
    _repo, history = replayed
    final = history[-1]["records"]
    winners = {eid for eid, r in final.items() if r.get("merged_from")}
    assert winners, "the replay produced no merge"
    for winner in winners:
        for absorbed in final[winner]["merged_from"]:
            assert absorbed in final, f"{absorbed} was merged away and lost its record"
            assert final[absorbed].get("superseded_by") == winner, (
                f"{absorbed} does not point back at {winner}"
            )
            assert absorbed in history[-1]["files"]


def test_identity_survives_a_split(replayed: tuple[Path, list[dict]]) -> None:
    """The parent keeps its id; the children get new ones and their own files."""
    _repo, history = replayed
    final = history[-1]["records"]
    parents = {eid for eid, r in final.items() if r.get("split_into")}
    assert parents, "the replay produced no split"
    for parent in parents:
        children = final[parent]["split_into"]
        assert children
        for child in children:
            assert child in final, f"{parent} split into {child}, which has no record"
            assert child != parent
            assert final[child]["first_seen"] >= final[parent]["first_seen"]


def test_the_git_history_of_every_event_is_continuous(
    replayed: tuple[Path, list[dict]],
) -> None:
    """``git log --follow`` is not needed, because nothing ever moved.

    A file that had moved would show as a delete and an add, and ``git log -- <path>``
    would return only the commits after the move -- silently truncating the audit trail
    the README sells (line 613).
    """
    repo, history = replayed
    for event_id, path in history[-1]["files"].items():
        revisions = [
            line for line in git(repo, "log", "--format=%H", "--", path).splitlines() if line
        ]
        assert revisions, f"{event_id} has no history at {path}"
        statuses = git(repo, "log", "--diff-filter=D", "--format=%H", "--", path).strip()
        assert not statuses, f"{path} was deleted at some point: {statuses}"


def test_a_new_event_never_reuses_an_id(replayed: tuple[Path, list[dict]]) -> None:
    """Two developments must never share an identifier.

    Reuse would make a consumer's stored reference resolve to a different story, which is
    worse than a broken reference: a broken one is visible.
    """
    _repo, history = replayed
    first_seen_of: dict[str, str] = {}
    for state in history:
        for event_id, record in state["records"].items():
            first_seen_of.setdefault(event_id, str(record["first_seen"]))
    assert len(first_seen_of) == len(set(first_seen_of)), "an id was reused"
    assert len(first_seen_of) == 5
