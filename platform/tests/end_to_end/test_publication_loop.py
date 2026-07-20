"""The Phase 1 exit gate, executable (BUILD_PLAN 1.3, guide §28, §35.8).

Restated from BUILD_PLAN 1.3, verbatim, as seven steps:

1. build fixtures into temp repo ``A`` at pinned ``build_time``;
2. build the same fixtures at the same ``build_time`` into temp repo ``B``;
3. assert ``A`` and ``B`` are byte-identical across every generated file;
4. replay all ten scenarios, committing each;
5. reconstruct what changed using **only** the CLI and ``git diff`` -- never the store;
6. assert the reconstruction equals the known-true change set, per scenario;
7. assert no invalid artifact was ever committed.

Step 5 is the whole point, and it is the step most easily faked. The reconstruction here
runs the installed ``gitnews`` console script in a **subprocess**, against a repository
directory, with the fixture corpus not on its path in any usable sense -- so it cannot
consult the store even by accident. Importing the CLI and calling a function would prove
that two objects in one process agree; spawning the binary proves a consumer with nothing
but a clone can answer the question.

The known-true answer comes from the scenario files' ``expected_change_types``, which are
hand-written declarations in the corpus, independent of anything the publisher computed.
Comparing the publisher's answer to the publisher's answer would pass whatever it did.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Final

import pytest

from gitnews.schemas import validate_or_raise
from gitnews.store import ScenarioTimeline

from integration.ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    git,
    init_repo,
    load_corpus,
    load_timeline,
    publish_state,
    scenario_timeline,
    tracked_files,
    tree_bytes,
)

pytestmark = pytest.mark.e2e

PLATFORM_DIR: Final = Path(__file__).resolve().parents[2]
GITNEWS: Final = Path(sys.executable).parent / "gitnews"


# --------------------------------------------------------------------------------------
# the consumer: CLI + git only
# --------------------------------------------------------------------------------------


def cli(repo: Path, *args: str) -> dict[str, Any]:
    """Run the installed ``gitnews`` binary against ``repo`` and parse its JSON.

    A subprocess, not an in-process runner. The claim under test is that *a consumer* can
    reconstruct the truth from a clone; a consumer is a separate process holding a
    directory, and anything that shares an interpreter with the publisher is not one.
    """
    if not GITNEWS.exists():  # pragma: no cover -- environment guard
        pytest.fail(f"the gitnews console script is not installed at {GITNEWS}")
    completed = subprocess.run(
        [str(GITNEWS), "--repo", str(repo), "--json", *args],
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": "/nonexistent",
            "LC_ALL": "C",
            "LANG": "C",
            "TZ": "UTC",
        },
        cwd=str(repo),
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"gitnews {' '.join(args)} failed ({completed.returncode}):\n"
            f"{completed.stdout}\n{completed.stderr}"
        )
    return json.loads(completed.stdout)


#: Git's canonical empty tree. The first publication has no parent commit, so ``HEAD~1``
#: does not resolve; diffing against the empty tree is how a consumer asks "what did the
#: very first batch introduce" without special-casing it in their own code.
EMPTY_TREE: Final = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def parent_of(repo: Path, commit: str) -> str:
    """``commit``'s parent, or the empty tree for a root commit."""
    parents = git(repo, "rev-list", "--parents", "-n", "1", commit).split()
    return parents[1] if len(parents) > 1 else EMPTY_TREE


def cli_changes(repo: Path, commit: str) -> list[dict[str, Any]]:
    """Every row the CLI reports for one commit, ``removed`` included."""
    payload = cli(repo, "diff", "--commits", f"{parent_of(repo, commit)}..{commit}")
    return list(payload["changes"])


def reconstruct_from_cli(repo: Path, commit: str) -> dict[str, str]:
    """What the CLI says one commit *changed*, as ``{event_id: change_type}``.

    ``removed`` rows are excluded, and the exclusion is the contract rather than a
    convenience: ``removed`` is not a member of the ChangeType enum (BUILD_PLAN §2.5). An
    event leaving the active window says nothing changed about the event, only about the
    window -- no new version, no rewritten file. Folding it in here would make a window exit
    indistinguishable from a story being withdrawn, which is the single most consequential
    confusion this vocabulary exists to prevent. See :func:`reconstruct_removed_from_cli`.
    """
    return {
        str(change["event_id"]): str(change["change_type"])
        for change in cli_changes(repo, commit)
        if str(change["change_type"]) != "removed"
    }


def reconstruct_removed_from_cli(repo: Path, commit: str) -> list[str]:
    """Which events the CLI says left the window at one commit, sorted."""
    return sorted(
        str(change["event_id"])
        for change in cli_changes(repo, commit)
        if str(change["change_type"]) == "removed"
    )


def reconstruct_removed_from_git(repo: Path, commit: str) -> list[str]:
    """The same answer from the committed manifest, with no gitnews code involved."""
    return sorted(str(event_id) for event_id in _manifest_at(repo, commit)["removed"])


def _manifest_at(repo: Path, commit: str) -> dict[str, Any]:
    """The single update manifest one commit wrote, read straight out of Git."""
    manifest_paths = [
        path
        for path in git(repo, "show", "--name-only", "--format=", commit).splitlines()
        if path.startswith("updates/")
    ]
    assert len(manifest_paths) == 1, f"{commit} touched {manifest_paths} manifests"
    return json.loads(git(repo, "show", f"{commit}:{manifest_paths[0]}").strip())


def reconstruct_from_git(repo: Path, commit: str) -> dict[str, str]:
    """The same answer derived from ``git`` alone, with no gitnews code involved.

    A second, independent reconstruction. The CLI and this share no code, so if they agree
    with each other *and* with the corpus's declaration, three independent things agree --
    and a bug would have to appear in all three identically to hide.
    """
    record = _manifest_at(repo, commit)
    return {
        event_id: bucket
        for bucket in record["counts"]
        if bucket != "removed"
        for event_id in record[bucket]
    }


# --------------------------------------------------------------------------------------
# steps 1-3: byte-identical rebuild
# --------------------------------------------------------------------------------------


def test_two_builds_of_one_snapshot_are_byte_identical(tmp_path: Path) -> None:
    """BUILD_PLAN 1.3 steps 1-3, and guide §16.2's exact wording.

    Both repositories are built from the same store at the same pinned ``build_time``, into
    different directories, and compared as bytes. Different directories matter: an absolute
    path leaking into an artifact would pass a same-directory comparison forever.

    The corpus is loaded from disk **once per build**, not shared between them. The gate's
    wording is *"given a fixed fixture database"*, and reusing one in-memory store would
    deduplicate the load -- the directory glob, the JSON parse, the dict construction -- out
    of the very comparison meant to prove it deterministic. A store whose row order was not
    stable is precisely what a real database supplies, and a shared object cannot see it.
    """
    repo_a = init_repo(tmp_path / "A")
    repo_b = init_repo(tmp_path / "B")

    result_a = publish_state(
        load_corpus(), repo_a, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    result_b = publish_state(
        load_corpus(), repo_b, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )

    assert result_a.committed and result_b.committed
    assert result_a.manifest == result_b.manifest
    assert result_a.message == result_b.message
    assert result_a.written == result_b.written

    tree_a, tree_b = tree_bytes(repo_a), tree_bytes(repo_b)
    assert sorted(tree_a) == sorted(tree_b), (
        f"different file sets: {sorted(set(tree_a) ^ set(tree_b))}"
    )
    differing = sorted(path for path in tree_a if tree_a[path] != tree_b[path])
    assert not differing, f"{len(differing)} artifact(s) differ between builds: {differing}"

    # The commit hash too. Identical content, identical author, identical pinned dates --
    # so identical SHA. This is the strongest available statement of the gate, because a
    # matching hash covers the tree, the message, and the metadata in one number.
    assert result_a.commit == result_b.commit, (
        "identical inputs produced different commit hashes; something in the commit "
        "metadata is not pinned"
    )


def test_a_full_replay_is_byte_identical_too(tmp_path: Path) -> None:
    """Determinism has to survive ten commits, not just one.

    A single build can be reproducible while the *sequence* is not -- if any step reads
    state left by the previous one in a path-dependent way, the divergence appears at step
    three and never at step one.

    One timeline load per replay, for the reason given in
    :func:`test_two_builds_of_one_snapshot_are_byte_identical`.
    """
    repos = []
    for name in ("A", "B"):
        timeline = load_timeline()
        repo = init_repo(tmp_path / name)
        for step, store in timeline.replay():
            publish_state(
                store, repo, build_time=step.published_at, build_id=step.build_id
            )
        repos.append(repo)

    tree_a, tree_b = tree_bytes(repos[0]), tree_bytes(repos[1])
    assert sorted(tree_a) == sorted(tree_b)
    differing = sorted(path for path in tree_a if tree_a[path] != tree_b[path])
    assert not differing, f"replayed builds differ at: {differing}"

    log_a = git(repos[0], "log", "--format=%H %T %s")
    log_b = git(repos[1], "log", "--format=%H %T %s")
    assert log_a == log_b, "two replays produced different histories"


def test_a_clone_of_the_ledger_is_byte_identical(tmp_path: Path) -> None:
    """``git clone`` is the product's distribution mechanism (README line 48).

    A ledger that is only correct in the directory it was built in is not a ledger. This
    also catches anything the working tree holds that Git does not track.
    """
    origin = init_repo(tmp_path / "origin")
    publish_state(
        corpus_store(), origin, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "--quiet", str(origin), str(clone)],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"},
    )
    assert tree_bytes(clone) == tree_bytes(origin)


# --------------------------------------------------------------------------------------
# steps 4-7: replay, reconstruct, verify
# --------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


@pytest.fixture(scope="module")
def ledger(
    tmp_path_factory: pytest.TempPathFactory, timeline: ScenarioTimeline
) -> tuple[Path, list[Any], list[str]]:
    """Step 4: the ten scenarios, each published as a real commit.

    Returns the repository, the steps, and the commit hash each produced. Module-scoped so
    the ten publications happen once and every assertion below reads the same ledger --
    which is also what a consumer would be looking at.
    """
    repo = init_repo(tmp_path_factory.mktemp("e2e") / "ledger")
    steps, commits = [], []
    for step, store in timeline.replay():
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        assert result.committed, f"{step.filename} produced no commit"
        assert result.commit
        steps.append(step)
        commits.append(result.commit)
    return repo, steps, commits


def test_the_replay_produced_one_commit_per_scenario(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    repo, steps, commits = ledger
    assert len(steps) == 10
    assert len(commits) == 10
    assert len(set(commits)) == 10, "two scenarios produced the same commit"
    history = [line for line in git(repo, "log", "--format=%H", "--reverse").splitlines() if line]
    assert history == commits


def test_the_cli_reconstructs_every_scenario_from_the_diff_alone(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """BUILD_PLAN 1.3 steps 5 and 6 -- the assertion the whole product rests on.

    *"If the consumer can reconstruct the truth from the diff alone, the product works. If
    it cannot, nothing else matters."*

    Compared against ``expected_change_types``, which is written into the scenario file by
    hand and never computed. So this is a three-way agreement between the corpus's
    declaration, the publisher's classification, and what a separate process can read back
    out of a Git repository.
    """
    repo, steps, commits = ledger
    for step, commit in zip(steps, commits, strict=True):
        reconstructed = reconstruct_from_cli(repo, commit)
        assert reconstructed == dict(step.expected_change_types), (
            f"{step.filename}: the CLI reconstructed {reconstructed} from the diff, "
            f"but the scenario declares {dict(step.expected_change_types)}"
        )


def test_git_alone_reconstructs_every_scenario_too(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """The same reconstruction with no GIT News code in the path at all.

    ``git show`` plus ``json.loads``. If this disagrees with the CLI, one of the two is
    interpreting the published record rather than reading it.
    """
    repo, steps, commits = ledger
    for step, commit in zip(steps, commits, strict=True):
        assert reconstruct_from_git(repo, commit) == dict(step.expected_change_types), (
            f"{step.filename}: git-only reconstruction disagrees with the scenario"
        )
        assert reconstruct_from_git(repo, commit) == reconstruct_from_cli(repo, commit)


def test_a_consumer_can_reconstruct_a_window_exit(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """``removed`` end to end -- the only change class that produces a ``-``.

    Until scenario 09 existed every scenario carried an empty ``removed`` array, so the
    proof that §1.3 calls "the point" never once emitted a minus and never showed that a
    consumer can tell "this story left the feed" from "this story was withdrawn". Those are
    different facts with different consequences and the ledger has to distinguish them.

    Three independent answers again: the scenario's hand-written ``removed`` list, the CLI's
    reconstruction from the diff, and the manifest read straight out of Git.
    """
    repo, steps, commits = ledger
    exits = 0
    for step, commit in zip(steps, commits, strict=True):
        declared = sorted(step.removed)
        assert reconstruct_removed_from_cli(repo, commit) == declared, (
            f"{step.filename}: the CLI reconstructed a different window exit"
        )
        assert reconstruct_removed_from_git(repo, commit) == declared, (
            f"{step.filename}: the manifest disagrees with the scenario"
        )
        exits += len(declared)
    assert exits, "the replay produced no window exit at all"


def test_a_window_exit_rewrites_no_event_file(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """Removal is a property of the window, not of the event (guide §17.2).

    The commit that ejects four events from the feed must touch ``latest.*`` and the
    manifest and nothing under ``events/``. Rewriting them would put a delete-plus-add in
    the diff for four stories nobody changed, and every consumer watching those paths would
    be woken for no reason.
    """
    repo, steps, commits = ledger
    for step, commit in zip(steps, commits, strict=True):
        if not step.removed:
            continue
        touched = git(repo, "show", "--name-only", "--format=", commit).splitlines()
        assert not [path for path in touched if path.startswith("events/")], (
            f"{step.filename} rewrote event files while only removing from the window"
        )
        assert any(path.startswith("updates/") for path in touched)
        assert "latest.json" in touched


def test_the_commit_subject_projects_every_change_class_correctly(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """BUILD_PLAN §2.5's symbol table, asserted on real commit subjects.

    The two ends of the table are the ones worth pinning. A window exit must show ``-``, and
    ``metadata_only`` must show *nothing* -- a subject claiming material change where a slug
    was rewritten trains every consumer to stop reading subjects, and once that happens the
    rest of the ledger is just files.
    """
    repo, steps, commits = ledger
    subjects = {
        step.name: git(repo, "show", "--format=%s", "--no-patch", commit).strip()
        for step, commit in zip(steps, commits, strict=True)
    }

    assert subjects["removed"] == "news: 2026-07-22T19:00Z -4", subjects["removed"]

    # No symbol at all: the honest rendering of a batch that published bytes, none of them
    # material. The timestamp is the whole subject.
    assert subjects["metadata_only"] == "news: 2026-07-22T20:00Z", subjects["metadata_only"]

    # Tokenized rather than substring-searched. ``-`` appears inside every subject already,
    # as the date's own separator, so ``"-" not in subject`` would be a test that can only
    # fail -- and one that passed here would be reporting on the calendar, not the ledger.
    for name, subject in subjects.items():
        tokens = subject.split()
        assert tokens[0] == "news:"
        for token in tokens[2:]:
            assert token[0] in "+~!-", f"{name}: unexpected subject token {token!r}"
    assert len(subjects["metadata_only"].split()) == 2, "metadata_only projected a symbol"


def test_a_metadata_only_change_moves_no_score_and_no_ranking(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """The other half of ``metadata_only``: it must not move a score.

    A slug rewrite that nudged ``last_updated`` would raise the event's freshness and its
    position in every ranking with it, and the diff a consumer pulls would be dominated by
    churn attributable to nothing.

    Note what is *not* asserted: that ``rankings/`` is untouched. Rankings are regenerated
    wholesale on every build and their ``rank_score`` decays with elapsed time by design --
    confining that churn to one artifact family is exactly what lets every event file stay
    byte-stable (ADR-0006). The assertion is therefore on the numbers a metadata edit must
    not be able to reach: stored ``importance``, and the ranked order.
    """
    repo, steps, commits = ledger
    index = [step.name for step in steps].index("metadata_only")
    commit = commits[index]
    before = parent_of(repo, commit)

    event_id = next(iter(steps[index].expected_change_types))
    path = f"events/2026/07/19/18/{event_id}.json"
    old = json.loads(git(repo, "show", f"{before}:{path}"))
    new = json.loads(git(repo, "show", f"{commit}:{path}"))
    assert new["slug"] != old["slug"], "the scenario did not actually rewrite the slug"
    for field in ("importance", "confidence", "last_updated", "status", "headline"):
        assert new[field] == old[field], f"metadata_only moved {field}"

    for profile in ("global", "business", "politics"):
        old_ranking = json.loads(git(repo, "show", f"{before}:rankings/{profile}.json"))
        new_ranking = json.loads(git(repo, "show", f"{commit}:rankings/{profile}.json"))
        assert [e["event_id"] for e in new_ranking["entries"]] == [
            e["event_id"] for e in old_ranking["entries"]
        ], f"a metadata_only batch reordered rankings/{profile}.json"
        assert [e["importance"] for e in new_ranking["entries"]] == [
            e["importance"] for e in old_ranking["entries"]
        ], f"a metadata_only batch moved importance in rankings/{profile}.json"


def test_the_cli_never_reads_the_store(
    ledger: tuple[Path, list[Any], list[str]], tmp_path: Path
) -> None:
    """Guide §35.8: a client able to consult the database would prove nothing.

    The ledger is copied somewhere with no fixture corpus anywhere above it and the
    reconstruction is run again. If the CLI were reaching the store, the copy would answer
    differently -- or fail.
    """
    repo, steps, commits = ledger
    isolated = tmp_path / "isolated" / "clone"
    isolated.parent.mkdir(parents=True)
    shutil.copytree(repo, isolated)

    for step, commit in zip(steps, commits, strict=True):
        assert reconstruct_from_cli(isolated, commit) == dict(step.expected_change_types)


def test_the_latest_batch_is_reconstructible_with_no_arguments(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """The agent's case (guide §35.8): pull, ask what moved, get an answer.

    ``gitnews diff`` with no range must describe the most recent batch, because an agent
    that had to know the commit range in order to ask what changed would need the thing it
    is asking for.
    """
    repo, steps, _commits = ledger
    payload = cli(repo, "diff")
    reconstructed = {
        str(change["event_id"]): str(change["change_type"])
        for change in payload["changes"]
    }
    assert reconstructed == dict(steps[-1].expected_change_types)


def test_the_cli_and_the_feed_agree_on_the_final_state(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """After ten scenarios, what the consumer sees is what the ledger holds."""
    repo, _steps, _commits = ledger
    payload = cli(repo, "latest")
    published = json.loads((repo / "latest.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in payload["events"]] == [
        summary["id"] for summary in published["events"]
    ]
    assert payload["data_status"] == "fixture"


def test_a_consumer_can_follow_one_event_across_its_whole_life(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """The retracted event, from first publication to withdrawal, through the CLI only.

    This is the README's central promise made concrete: an event arrives, develops, is
    confirmed, and is withdrawn, and every one of those transitions is recoverable from the
    published record without asking anyone.
    """
    repo, steps, commits = ledger
    retracted = [
        event_id
        for step in steps
        for event_id, change in step.expected_change_types.items()
        if change == "retracted"
    ]
    assert retracted, "the replay produced no retraction"
    event_id = retracted[0]

    seen: list[str] = []
    for commit in commits:
        change = reconstruct_from_cli(repo, commit).get(event_id)
        if change:
            seen.append(change)
    assert seen[0] == "added", f"the first thing that happened to {event_id} was {seen[0]}"
    assert seen[-1] == "retracted"
    assert len(seen) >= 3, f"only {len(seen)} transitions recovered for {event_id}"

    detail = cli(repo, "event", event_id)
    assert detail["event"]["status"] == "retracted"

    history = cli(repo, "history", event_id)
    assert len(history["versions"]) == len(seen), (
        "the number of committed states does not match the number of reported changes"
    )


# --------------------------------------------------------------------------------------
# step 7: no invalid artifact was ever committed
# --------------------------------------------------------------------------------------


SCHEMA_OF: Final = {
    "latest.json": "latest",
    "sources/registry.json": "source-registry",
}


def schema_for(path: str) -> str | None:
    if path.startswith("events/"):
        return "event"
    if path.startswith("rankings/"):
        return "ranking"
    if path.startswith("updates/"):
        return "update"
    if path.startswith("corrections/"):
        return "correction"
    return SCHEMA_OF.get(path)


def test_no_invalid_artifact_was_ever_committed(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """Every version of every artifact, at every commit -- not just the final state.

    Guide §26.2 asks for *zero* invalid-schema commits, which is a statement about history.
    Validating only ``HEAD`` would miss a build that published something broken and a later
    build that quietly fixed it, and the broken state would still be what a consumer who
    pulled at the wrong minute received.
    """
    repo, _steps, commits = ledger
    checked = 0
    for commit in commits:
        for path in git(repo, "ls-tree", "-r", "--name-only", commit).splitlines():
            schema = schema_for(path)
            if schema is None:
                continue
            blob = git(repo, "show", f"{commit}:{path}")
            if path.endswith(".jsonl"):
                for index, line in enumerate(blob.splitlines(), start=1):
                    if line.strip():
                        try:
                            validate_or_raise(json.loads(line), schema)
                        except Exception as exc:  # noqa: BLE001 -- report which commit
                            pytest.fail(f"{commit[:8]}:{path}:{index} invalid: {exc}")
                        checked += 1
            else:
                try:
                    validate_or_raise(json.loads(blob), schema)
                except Exception as exc:  # noqa: BLE001
                    pytest.fail(f"{commit[:8]}:{path} invalid: {exc}")
                checked += 1
    assert checked > 50, f"only {checked} records validated; the sweep is not covering much"


def test_the_cli_validator_passes_on_the_published_ledger(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """And the consumer's own validator agrees, from outside the process.

    ``gitnews validate`` is what a mirror operator would run. If the publisher's gate and
    the consumer's validator disagreed about the same repository, one of them is wrong
    about the public contract.
    """
    repo, _steps, _commits = ledger
    payload = cli(repo, "validate")
    assert payload.get("ok") is True, payload


def test_every_committed_state_was_a_complete_ledger(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """At every commit the repository is internally consistent, not only at the end.

    A consumer pulls at an arbitrary moment. "Correct once the replay finishes" is not a
    property they can use.
    """
    repo, _steps, commits = ledger
    for commit in commits:
        paths = set(git(repo, "ls-tree", "-r", "--name-only", commit).splitlines())
        assert "latest.json" in paths, f"{commit[:8]} has no feed"
        assert any(p.startswith("updates/") for p in paths), f"{commit[:8]} has no manifest"
        assert any(p.startswith("events/") for p in paths), f"{commit[:8]} has no events"

        feed = json.loads(git(repo, "show", f"{commit}:latest.json"))
        for summary in feed["events"]:
            assert summary["path"] in paths, (
                f"{commit[:8]}: latest.json points at {summary['path']}, which is not in "
                f"that commit"
            )


def test_the_final_tree_is_exactly_the_corpus(
    ledger: tuple[Path, list[Any], list[str]],
) -> None:
    """Replaying the ten steps lands on the same ledger a one-shot build produces.

    Not the same bytes -- the two carry different ``build_id`` and ``published_at`` stamps,
    which is correct -- but the same events, at the same versions, in the same places.
    """
    repo, _steps, _commits = ledger
    published = {
        str(json.loads((repo / path).read_text(encoding="utf-8"))["id"]): json.loads(
            (repo / path).read_text(encoding="utf-8")
        )
        for path in tracked_files(repo)
        if path.startswith("events/")
    }
    corpus = {str(e["id"]): e for e in corpus_store().list_events()}
    assert sorted(published) == sorted(corpus)
    for event_id, record in corpus.items():
        for field in ("version", "status", "headline", "importance", "confidence", "first_seen", "last_updated"):
            assert published[event_id][field] == record[field], f"{event_id}.{field}"
