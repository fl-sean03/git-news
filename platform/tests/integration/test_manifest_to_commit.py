"""publisher -> manifest -> commit message (guide §23.2).

Three descriptions of one batch have to agree: the manifest written to
``updates/YYYY/MM/DD/HHMM.jsonl``, the commit subject ``news: ... +5 ~2 !1 -1``, and the
files the commit actually touched. A consumer picks whichever is cheapest -- ``git log
--oneline`` for a human, the manifest for an agent, ``git diff --name-only`` for a
synchroniser -- and all three must answer the same question the same way.

Driven by the eight-scenario timeline rather than by hand-built states, because the
interesting disagreements are the ones a real transition produces.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gitnews.publisher import (
    CHANGE_TYPES,
    MANIFEST_BUCKETS,
    SYMBOLS,
    commit_subject,
    event_path,
    symbol_counts,
)
from gitnews.store import ScenarioTimeline

from .ledger import (
    build_context,
    git,
    init_repo,
    publish_state,
    scenario_timeline,
    tracked_files,
)


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


def replay(repo: Path, timeline: ScenarioTimeline) -> list[tuple]:
    """Publish every step and return ``(step, result, manifest)`` for each."""
    out = []
    for step, store in timeline.replay():
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        out.append((step, result, result.manifest))
    return out


@pytest.fixture
def replayed(tmp_path: Path, timeline: ScenarioTimeline) -> tuple[Path, list[tuple]]:
    repo = init_repo(tmp_path / "ledger")
    return repo, replay(repo, timeline)


def test_every_step_commits(replayed: tuple[Path, list[tuple]]) -> None:
    _repo, steps = replayed
    for step, result, _manifest in steps:
        assert result.committed, f"{step.filename} produced no commit"
        assert result.message


def test_manifest_matches_the_scenarios_declared_change_types(
    replayed: tuple[Path, list[tuple]],
) -> None:
    """The publisher's independent classification equals the corpus's declaration.

    The scenario file states what the step means; the publisher derives it by diffing
    published state. Two independently-produced answers -- which is the only kind of
    comparison that can fail. Asking the publisher what it thinks and asserting it equals
    what the publisher thinks would pass whatever the publisher did.
    """
    for step, _result, manifest in replayed[1]:
        derived = {
            event_id: bucket
            for bucket in CHANGE_TYPES
            for event_id in manifest[bucket]
        }
        assert derived == dict(step.expected_change_types), (
            f"{step.filename}: publisher classified {derived}, corpus declares "
            f"{dict(step.expected_change_types)}"
        )


def test_commit_subject_counts_equal_the_manifest(
    replayed: tuple[Path, list[tuple]],
) -> None:
    """``+A ~M !C -R`` is a projection of the manifest, so it cannot disagree with it."""
    repo, steps = replayed
    subjects = [
        line
        for line in git(repo, "log", "--format=%s", "--reverse").splitlines()
        if line
    ]
    assert len(subjects) == len(steps)
    for (step, _result, manifest), subject in zip(steps, subjects, strict=True):
        ctx = build_context(step.published_at, step.build_id)
        assert subject == commit_subject(manifest, ctx)
        counts = symbol_counts(manifest)
        # Tokenised rather than substring-matched: the timestamp contains "-0", so a naive
        # `"-0" in subject` reports a removed-count that is not there.
        tokens = subject.split()[2:]
        for symbol, buckets in SYMBOLS.items():
            expected = sum(len(manifest[bucket]) for bucket in buckets)
            assert counts[symbol] == expected
            present = [t for t in tokens if t.startswith(symbol)]
            assert present == ([f"{symbol}{expected}"] if expected else []), (
                f"{step.filename}: subject {subject!r} disagrees with manifest on {symbol!r}"
            )


def test_metadata_only_never_reaches_a_commit_symbol(
    replayed: tuple[Path, list[tuple]],
) -> None:
    """BUILD_PLAN 2.5. A subject that claims material change where a slug moved trains
    every consumer to stop reading subjects."""
    for _step, _result, manifest in replayed[1]:
        projected = {bucket for buckets in SYMBOLS.values() for bucket in buckets}
        assert "metadata_only" not in projected
        assert manifest["counts"]["metadata_only"] == len(manifest["metadata_only"])


def test_manifest_is_committed_beside_the_commit_it_describes(
    replayed: tuple[Path, list[tuple]],
) -> None:
    repo, steps = replayed
    for step, result, manifest in steps:
        ctx = build_context(step.published_at, step.build_id)
        path = repo / ctx.update_path
        assert path.is_file(), f"{step.filename}: no manifest at {ctx.update_path}"
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert rows == [manifest]
        assert ctx.update_path in result.written


def test_the_files_a_commit_touched_are_the_files_the_manifest_implies(
    replayed: tuple[Path, list[tuple]],
) -> None:
    """Every event file in a commit's diff is named by that commit's manifest, and vice
    versa.

    This is the join a consumer makes: read the manifest, fetch the named event files.
    An event whose file moved without appearing in the manifest is a silent change; an
    event named in the manifest whose file did not move is a change that never happened.
    """
    repo, steps = replayed
    commits = [line for line in git(repo, "log", "--format=%H", "--reverse").splitlines() if line]
    events_by_id = {}
    for step, _result, _manifest in steps:
        for event in step.events:
            events_by_id[str(event["id"])] = event

    for (step, _result, manifest), commit in zip(steps, commits, strict=True):
        touched = {
            path
            for path in git(
                repo, "show", "--name-only", "--format=", commit
            ).splitlines()
            if path.startswith("events/")
        }
        declared = {
            event_path(events_by_id[event_id])
            for bucket in CHANGE_TYPES
            for event_id in manifest[bucket]
        }
        assert touched == declared, f"{step.filename}: diff {sorted(touched)}"


def test_removed_never_rewrites_an_event_file(
    replayed: tuple[Path, list[tuple]],
) -> None:
    """An event leaving the active window is a statement about the window, not the event.

    Rewriting its file would put a delete-plus-add in the diff for a story nobody changed.
    """
    _repo, steps = replayed
    for step, _result, manifest in steps:
        overlap = set(manifest["removed"]) & {
            event_id for bucket in CHANGE_TYPES for event_id in manifest[bucket]
        }
        assert not overlap, f"{step.filename}: {overlap} both removed and rewritten"


def test_an_event_lands_in_at_most_one_bucket(
    replayed: tuple[Path, list[tuple]],
) -> None:
    for step, _result, manifest in replayed[1]:
        seen: dict[str, str] = {}
        for bucket in MANIFEST_BUCKETS:
            for event_id in manifest[bucket]:
                assert event_id not in seen, (
                    f"{step.filename}: {event_id} in both {seen[event_id]} and {bucket}"
                )
                seen[event_id] = bucket


def test_manifest_counts_never_lie(replayed: tuple[Path, list[tuple]]) -> None:
    """A consumer decides whether to fetch a batch from the counts alone."""
    for _step, _result, manifest in replayed[1]:
        for bucket in MANIFEST_BUCKETS:
            assert manifest["counts"][bucket] == len(manifest[bucket])


def test_base_commit_chains_the_history(replayed: tuple[Path, list[tuple]]) -> None:
    """Each manifest names the commit it was diffed against, so a consumer can walk back."""
    repo, steps = replayed
    commits = [line for line in git(repo, "log", "--format=%H", "--reverse").splitlines() if line]
    assert steps[0][2]["base_commit"] is None
    for index, (_step, _result, manifest) in enumerate(steps[1:], start=1):
        assert manifest["base_commit"] == commits[index - 1]


def test_no_commit_is_empty(replayed: tuple[Path, list[tuple]]) -> None:
    """``git diff HEAD@{1}..HEAD`` is the consumer's primary interface (README line 129).

    A commit that changed nothing would make it return nothing for an update that claims
    to have happened.
    """
    repo, steps = replayed
    commits = [line for line in git(repo, "log", "--format=%H", "--reverse").splitlines() if line]
    for commit in commits:
        names = git(repo, "show", "--name-only", "--format=", commit).strip()
        assert names, f"{commit} is an empty commit"


def test_the_final_tree_is_the_corpus(replayed: tuple[Path, list[tuple]]) -> None:
    """After eight steps the repository holds one file per corpus event, and no more."""
    repo, _steps = replayed
    events = {path for path in tracked_files(repo) if path.startswith("events/")}
    assert len(events) == 5
