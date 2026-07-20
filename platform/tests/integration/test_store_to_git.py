"""store -> publisher -> git repository (guide §23.2).

The unit suites prove each package correct against its own inputs. This one asks the
question none of them can: when the real fixture store is handed to the real publisher and
the result is committed by real ``git``, is what lands on disk the ledger the README
describes?

Nothing here constructs a record by hand. Every assertion is against the shipped corpus,
because the failures worth catching at this layer are the ones where two correct modules
disagree about a convention.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gitnews.publisher import ACTIVE_WINDOW, event_path
from gitnews.schemas import validate_or_raise
from gitnews.store import FixtureStore

from .ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    generated_paths,
    git,
    init_repo,
    publish_state,
    tracked_files,
)


@pytest.fixture
def store() -> FixtureStore:
    return corpus_store()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return init_repo(tmp_path / "ledger")


@pytest.fixture
def published(store: FixtureStore, repo: Path) -> Path:
    publish_state(store, repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID)
    return repo


def test_publication_commits_the_corpus(store: FixtureStore, repo: Path) -> None:
    result = publish_state(
        store, repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    assert result.committed
    assert result.commit is not None
    assert result.base_commit is None  # first publication into an empty repository
    assert git(repo, "status", "--porcelain").strip() == ""


def test_every_generated_file_is_tracked_by_git(published: Path) -> None:
    """No artifact may be written and left untracked.

    An untracked artifact is invisible to ``git pull`` -- the product's entire interface --
    while still being present on the publisher's disk, so the bug looks like nothing at all
    from inside the build and like a missing file from outside it.
    """
    assert generated_paths(published) == [
        path for path in tracked_files(published) if path in set(generated_paths(published))
    ]
    assert set(generated_paths(published)) <= set(tracked_files(published))


def test_the_ledger_contains_exactly_the_declared_artifact_families(published: Path) -> None:
    paths = set(tracked_files(published))
    assert "latest.json" in paths
    assert "latest.jsonl" in paths
    assert "latest.md" in paths
    assert "sources/registry.json" in paths
    assert "updates/2026/07/19/1900.jsonl" in paths
    assert "digests/daily/2026-07-19.md" in paths
    assert "corrections/2026-07.jsonl" in paths
    assert {p for p in paths if p.startswith("rankings/")} == {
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
    }


def test_every_event_file_sits_where_first_seen_says(
    store: FixtureStore, published: Path
) -> None:
    """Path is a function of ``first_seen`` alone, so a file never moves (guide §17.2)."""
    for event in store.list_events():
        target = published / event_path(event)
        assert target.is_file(), f"{event['id']} is not at {event_path(event)}"
        assert json.loads(target.read_text(encoding="utf-8"))["id"] == event["id"]


def test_every_committed_json_artifact_validates(published: Path) -> None:
    """Nothing invalid reached the branch (README line 823, guide §26.2)."""
    schema_of = {
        "latest.json": "latest",
        "sources/registry.json": "source-registry",
    }
    for path in tracked_files(published):
        target = published / path
        if path.startswith("events/"):
            validate_or_raise(json.loads(target.read_text(encoding="utf-8")), "event")
        elif path.startswith("rankings/"):
            validate_or_raise(json.loads(target.read_text(encoding="utf-8")), "ranking")
        elif path.startswith("updates/"):
            for line in target.read_text(encoding="utf-8").splitlines():
                validate_or_raise(json.loads(line), "update")
        elif path.startswith("corrections/"):
            for line in target.read_text(encoding="utf-8").splitlines():
                validate_or_raise(json.loads(line), "correction")
        elif path in schema_of:
            validate_or_raise(json.loads(target.read_text(encoding="utf-8")), schema_of[path])


def test_latest_json_and_jsonl_carry_identical_content_in_identical_order(
    published: Path,
) -> None:
    """The two machine feeds are one feed in two encodings.

    They are rendered by separate functions, so nothing but a test stops them drifting --
    and a consumer switching from ``.json`` to ``.jsonl`` for streaming would silently get
    a different feed.
    """
    document = json.loads((published / "latest.json").read_text(encoding="utf-8"))
    rows = [
        json.loads(line)
        for line in (published / "latest.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert document["events"] == rows


def test_summary_paths_point_at_files_that_exist(published: Path) -> None:
    document = json.loads((published / "latest.json").read_text(encoding="utf-8"))
    assert document["events"], "the corpus should not produce an empty active window"
    for summary in document["events"]:
        assert (published / summary["path"]).is_file(), summary["path"]


def test_ranking_paths_point_at_files_that_exist(published: Path) -> None:
    ranking_files = sorted((published / "rankings").glob("*.json"))
    assert ranking_files, "the build published no rankings; this test would pass vacuously"
    checked = 0
    for path in ranking_files:
        document = json.loads(path.read_text(encoding="utf-8"))
        for entry in document["entries"]:
            assert (published / entry["path"]).is_file(), entry["path"]
            checked += 1
    # A profile with no events in the active window is a legitimate empty ranking -- 5 of the
    # 9 profiles are empty against this corpus -- so per-file emptiness is not an error. Every
    # file being empty is: it would retire the assertion above without ever failing it.
    assert checked, "no ranking entry was checked -- every published ranking was empty"


def test_active_window_membership_matches_the_published_rule(
    store: FixtureStore, published: Path
) -> None:
    """``latest.json`` lists exactly the events the window rule admits.

    Recomputed from the store against the published rule rather than trusted, because the
    window is the one place where "what the feed shows" and "what the ledger holds"
    legitimately differ, and a silent divergence there looks like missing news.
    """
    document = json.loads((published / "latest.json").read_text(encoding="utf-8"))
    listed = {summary["id"] for summary in document["events"]}
    expected = {
        str(event["id"])
        for event in store.list_events()
        if ACTIVE_WINDOW.contains(event, GOLDEN_BUILD_TIME)
    }
    assert listed == expected


def test_second_publication_of_unchanged_state_makes_no_commit(
    store: FixtureStore, published: Path
) -> None:
    """A build that found nothing to say must say nothing.

    Views carry ``generated_at`` and ``build_id``, so their bytes move on every build. If
    that were allowed to drive the commit decision, the history would record how often the
    publisher ran instead of what happened in the world.
    """
    head = git(published, "rev-parse", "HEAD").strip()
    result = publish_state(
        store,
        published,
        build_time="2026-07-19T19:05:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2G02",
    )
    assert not result.committed
    assert result.reason
    assert git(published, "rev-parse", "HEAD").strip() == head
    assert git(published, "status", "--porcelain").strip() == ""


def test_untouched_event_files_keep_their_bytes_across_builds(
    store: FixtureStore, published: Path
) -> None:
    """An event nobody changed must not be rewritten (ADR-0006, applied to provenance).

    ``published_at`` and ``provenance.build_id`` are stamped per build. Re-rendering every
    event on every batch would put all five in every diff, and the diff is the product.
    """
    before = {
        path: (published / path).read_bytes()
        for path in tracked_files(published)
        if path.startswith("events/")
    }
    changed = dict(store.list_events()[0])
    changed["headline"] = "Kestrel Port Authority extends the transhipment advisory"
    changed["version"] = int(changed["version"]) + 1
    changed["last_updated"] = "2026-07-19T19:30:00Z"

    publish_state(
        FixtureStore(
            registry={
                "schema_version": "0.1.0",
                "data_status": "fixture",
                "generated_at": GOLDEN_BUILD_TIME,
                "publishers": list(store.list_publishers()),
            },
            source_documents=store.list_source_documents(),
            event_history={
                str(event["id"]): [changed if event["id"] == changed["id"] else event]
                for event in store.list_events()
            },
            corrections=store.list_corrections(),
        ),
        published,
        build_time="2026-07-19T19:35:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2G03",
    )

    after = {
        path: (published / path).read_bytes()
        for path in tracked_files(published)
        if path.startswith("events/")
    }
    moved = {path for path in before if before[path] != after.get(path)}
    assert moved == {event_path(changed)}, (
        "exactly one event file should have been rewritten; "
        f"these moved: {sorted(moved)}"
    )
