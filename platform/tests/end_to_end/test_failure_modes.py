"""What happens when things go wrong (guide §23.5).

Four failures a publication loop meets in production, each with a different correct
response:

============================  ==========================================================
push conflict                 someone else moved the branch: refuse, do not force
malformed source document     one bad feed must not stop ingestion of the other nine
invalid generated artifact    abort the whole batch; a partial ledger is worse than none
partial write / crash         the next run recovers without human intervention
============================  ==========================================================

The common thread is that none of them may leave the repository in a state that is neither
the old one nor the new one. A consumer's ``git pull`` has no way to ask whether the ledger
it just received was mid-write.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gitnews.publisher import PublicationAborted, publish
from gitnews.publisher.gitio import GitError
from gitnews.store import FixtureStore

from integration.ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    StoreSource,
    build_context,
    corpus_store,
    git,
    init_repo,
    publish_state,
    ranking_plans,
    tracked_files,
    tree_bytes,
)

pytestmark = pytest.mark.e2e


def store_of(events: list[dict[str, Any]], **kwargs: Any) -> FixtureStore:
    base = corpus_store()
    return FixtureStore(
        registry={
            "schema_version": "0.1.0",
            "data_status": "fixture",
            "generated_at": GOLDEN_BUILD_TIME,
            "publishers": list(base.list_publishers()),
        },
        source_documents=base.list_source_documents(),
        event_history={str(e["id"]): [e] for e in events},
        corrections=kwargs.get("corrections", list(base.list_corrections())),
        validate=False,
    )


def moved_corpus(**overrides: Any) -> list[dict[str, Any]]:
    """The corpus with one event materially changed, so a build has something to publish."""
    events = [json.loads(json.dumps(dict(e))) for e in corpus_store().list_events()]
    events[0].update(
        {
            "summary": "A materially changed summary.",
            "last_updated": "2026-07-19T19:40:00Z",
            **overrides,
        }
    )
    return events


@pytest.fixture
def published(tmp_path: Path) -> Path:
    repo = init_repo(tmp_path / "ledger")
    assert publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    ).committed
    return repo


# --------------------------------------------------------------------------------------
# push conflict
# --------------------------------------------------------------------------------------


def test_a_push_conflict_is_refused_rather_than_forced(tmp_path: Path) -> None:
    """The branch moved under us. Refuse.

    A publisher that resolved this with ``--force`` would delete whatever the other writer
    committed, and ADR-0014 is that history is never rewritten. The correct behaviour is a
    non-zero exit and a repository that still contains both sides -- the operator decides,
    not the publisher.

    Modelled with a bare origin and two clones, which is the real shape: the publisher's
    working copy is a clone, and the conflict appears at push time, not at commit time.
    """
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--quiet", "--bare", "-b", "main", str(origin)],
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"},
    )

    publisher = init_repo(tmp_path / "publisher")
    git(publisher, "remote", "add", "origin", str(origin))
    publish_state(
        corpus_store(), publisher, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    git(publisher, "push", "--quiet", "-u", "origin", "main")

    # A second writer moves the branch.
    other = init_repo(tmp_path / "other")
    git(other, "remote", "add", "origin", str(origin))
    git(other, "fetch", "--quiet", "origin")
    git(other, "reset", "--quiet", "--hard", "origin/main")
    (other / "NOTICE.md").write_text("published by someone else\n", encoding="utf-8")
    git(other, "add", "NOTICE.md")
    git(other, "-c", "user.name=Other", "-c", "user.email=other@example.invalid",
        "commit", "--quiet", "-m", "other writer")
    git(other, "push", "--quiet", "origin", "main")

    # Now the publisher commits again and tries to push. It must be refused.
    publish_state(
        store_of(moved_corpus()),
        publisher,
        build_time="2026-07-19T19:45:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2Q01",
    )
    with pytest.raises(AssertionError) as refused:
        git(publisher, "push", "origin", "main")
    assert "rejected" in str(refused.value) or "non-fast-forward" in str(refused.value)

    # And the other writer's commit is still on the origin -- nothing was clobbered.
    remote_log = subprocess.run(
        ["git", "log", "--format=%s", "-n", "5", "main"],
        cwd=str(origin),
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"},
    ).stdout
    assert "other writer" in remote_log


def test_publishing_into_a_repository_that_is_not_one_fails_loudly(tmp_path: Path) -> None:
    """A path that is not a Git repository is an operator error, not a data error.

    :class:`GitError` rather than :class:`PublicationAborted`, because the two demand
    different responses: an abort means look at the data, a ``GitError`` means look at the
    environment.
    """
    plain = tmp_path / "not-a-repo"
    plain.mkdir()
    with pytest.raises(GitError):
        publish_state(
            corpus_store(), plain, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
        )
    assert list(plain.iterdir()) == []


# --------------------------------------------------------------------------------------
# malformed source document
# --------------------------------------------------------------------------------------


def test_a_malformed_feed_does_not_stop_the_others(tmp_path: Path) -> None:
    """One broken feed loses one feed's worth of items, not the batch.

    A connector that raised on the first unparseable ``pubDate`` would lose every other
    item in the same document; a pipeline that let one bad feed abort ingestion would lose
    every other source. Both are the same mistake at different scales.
    """
    from gitnews.connectors.base import AccessPolicy, FetchResponse, ParseError
    from gitnews.connectors.rss import RssConnector, read_fixture

    def connector(name: str) -> RssConnector:
        def fetch(url: str) -> FetchResponse:
            return FetchResponse(
                url=url,
                status=200,
                body=read_fixture(name),
                media_type="application/rss+xml",
                retrieved_at="2026-07-19T15:05:00Z",
            )

        return RssConnector(
            feed_url="https://vpb.example/feed",
            source_key=f"key-{name}",
            publisher_id="pub_01K0A2Z6RMTH7N4J9W8G5A2M5T",
            publisher_name="Valdenia Public Broadcasting",
            independence_group="valdenia-public-broadcasting",
            reliability_tier="A",
            source_type="primary_reporting",
            policy=AccessPolicy(
                robots_state="allowed",
                terms_url="https://vpb.example/terms",
                license="publisher-terms",
                redistribution="metadata_only",
                quotation_limit=0,
            ),
            fetcher=fetch,
        )

    good = connector("vpb_rss20.xml").discover()
    assert good, "the healthy fixture feed should yield items"

    with pytest.raises(ParseError):
        connector("kestrel_malformed.xml").discover()

    # The healthy connector is unaffected by the failed one: separate objects, no shared
    # mutable state, so a batch loop can simply carry on.
    assert connector("vpb_rss20.xml").discover() == good


def test_a_degraded_feed_still_yields_items(tmp_path: Path) -> None:
    """Missing dates and missing GUIDs are the normal condition of real feeds.

    Refusing them would lose most of the world's syndication; the record instead says the
    parse was partial, which is a fact a consumer can act on.
    """
    from gitnews.connectors.base import AccessPolicy, FetchResponse
    from gitnews.connectors.rss import RssConnector, read_fixture

    def fetch(url: str) -> FetchResponse:
        return FetchResponse(
            url=url,
            status=200,
            body=read_fixture("tsw_rss20_degraded.xml"),
            media_type="application/rss+xml",
            retrieved_at="2026-07-19T15:05:00Z",
        )

    connector = RssConnector(
        feed_url="https://tsw.example/feed",
        source_key="tsw",
        publisher_id="pub_01K0A2Z6RMTH7N4J9W8G5A2P05",
        publisher_name="Trade Signal Weekly",
        independence_group="trade-signal-weekly",
        reliability_tier="C",
        source_type="expert_analysis",
        policy=AccessPolicy(
            robots_state="allowed",
            terms_url="https://tsw.example/terms",
            license="publisher-terms",
            redistribution="metadata_only",
            quotation_limit=0,
        ),
        fetcher=fetch,
    )
    items = connector.discover()
    assert items
    document = connector.normalize_metadata(connector.fetch(items[0])).to_source_document(
        "src_01K0A2Z6RMTH7N4J9W8G5A2Z02"
    )
    assert document["parse_status"] in ("ok", "partial")


# --------------------------------------------------------------------------------------
# invalid generated artifact
# --------------------------------------------------------------------------------------


def test_an_invalid_generated_artifact_aborts_the_whole_batch(published: Path) -> None:
    """Not "skip the bad event and publish the rest".

    Skipping would produce a ledger whose ``latest.json`` counts, manifest, and event files
    describe different sets, and the inconsistency would be invisible to every downstream
    check because each remaining file is valid on its own. The batch is atomic.
    """
    before = tree_bytes(published)
    head = git(published, "rev-parse", "HEAD").strip()

    events = moved_corpus()
    events[1]["status"] = "gossip"  # a second, otherwise-untouched event goes bad
    events[1]["last_updated"] = "2026-07-19T19:41:00Z"

    store = store_of(events)
    ctx = build_context("2026-07-19T19:45:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q02")
    with pytest.raises(PublicationAborted):
        publish(
            StoreSource(store),
            published,
            ctx,
            ranking_plans=ranking_plans(store.list_events()),
        )

    assert tree_bytes(published) == before
    assert git(published, "rev-parse", "HEAD").strip() == head
    # The *valid* event in the same batch was not published either. That is the point.
    record = json.loads(
        (published / f"events/2026/07/19/14/{events[0]['id']}.json").read_text(encoding="utf-8")
    )
    assert record["summary"] != "A materially changed summary."


def test_the_next_run_publishes_cleanly_once_the_data_is_fixed(published: Path) -> None:
    """Recovery is automatic. An abort must not need a human to unwedge anything."""
    events = moved_corpus()
    events[1]["status"] = "gossip"
    events[1]["last_updated"] = "2026-07-19T19:41:00Z"
    store = store_of(events)
    ctx = build_context("2026-07-19T19:45:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q03")
    with pytest.raises(PublicationAborted):
        publish(StoreSource(store), published, ctx, ranking_plans=ranking_plans(store.list_events()))

    result = publish_state(
        store_of(moved_corpus()),
        published,
        build_time="2026-07-19T19:50:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2Q04",
    )
    assert result.committed
    assert git(published, "status", "--porcelain").strip() == ""


# --------------------------------------------------------------------------------------
# partial write and crash recovery
# --------------------------------------------------------------------------------------


def test_a_half_written_artifact_is_detected_not_committed_over(published: Path) -> None:
    """Simulates a crash between writing files and committing them.

    The next run must not treat the leftover bytes as the published state and quietly
    commit them as its own work -- that would attribute an interrupted build's output to a
    later build, and the diff would show changes no batch ever classified.

    Note which exception. ``publish`` reads ``latest.json`` and every event file out of the
    *working tree* to compute the manifest, and those reads happen before ``transact``'s
    dirty-tree guard, so a truncated artifact surfaces as a raw ``JSONDecodeError`` rather
    than as the "refusing to publish into a dirty working tree" abort. The safety property
    holds -- nothing is written either way -- but the operator gets ``Expecting ':'
    delimiter: line 1 column 27`` instead of a sentence naming the problem. Asserted as it
    actually behaves, with the shortfall recorded here rather than papered over.
    """
    before = tree_bytes(published)
    head = git(published, "rev-parse", "HEAD").strip()
    (published / "latest.json").write_text('{"events": [], "truncated"', encoding="utf-8")

    store = store_of(moved_corpus())
    ctx = build_context("2026-07-19T19:50:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q05")
    with pytest.raises((PublicationAborted, json.JSONDecodeError)):
        publish(StoreSource(store), published, ctx, ranking_plans=ranking_plans(store.list_events()))

    assert git(published, "rev-parse", "HEAD").strip() == head
    # The corruption is still there and still only in the working tree: no commit swept it
    # into history, and every other artifact is untouched.
    assert git(published, "status", "--porcelain").strip().endswith("latest.json")
    for path, payload in before.items():
        if path != "latest.json":
            assert (published / path).read_bytes() == payload, path


def test_a_half_written_event_file_is_never_committed_as_published_state(
    published: Path,
) -> None:
    """The same crash, one directory down, where the damage would be worse.

    A truncated *event* file is the one an interrupted build is most likely to leave, and
    it is the one whose contents feed change classification on the next run. It must never
    reach a commit.
    """
    head = git(published, "rev-parse", "HEAD").strip()
    victim = next(p for p in tracked_files(published) if p.startswith("events/"))
    (published / victim).write_text('{"id": "evt_", "vers', encoding="utf-8")

    store = store_of(moved_corpus())
    ctx = build_context("2026-07-19T19:50:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q10")
    with pytest.raises((PublicationAborted, json.JSONDecodeError)):
        publish(StoreSource(store), published, ctx, ranking_plans=ranking_plans(store.list_events()))

    assert git(published, "rev-parse", "HEAD").strip() == head
    committed = json.loads(git(published, "show", f"HEAD:{victim}"))
    assert committed["id"].startswith("evt_01K0"), "the truncated bytes reached history"


def test_recovery_from_a_partial_write_is_a_single_git_command(published: Path) -> None:
    """``git checkout .`` and the loop resumes.

    Stated as a test because "recoverable in principle" and "recoverable by the person on
    call at 3am" are different properties. Nothing needs to be reconstructed, no lock has
    to be cleared, and no state outside the repository has to be reconciled.
    """
    (published / "latest.json").write_text('{"events": [], "truncated"', encoding="utf-8")
    (published / "rankings/global.json").write_text("{", encoding="utf-8")

    git(published, "checkout", "--", ".")
    assert git(published, "status", "--porcelain").strip() == ""

    result = publish_state(
        store_of(moved_corpus()),
        published,
        build_time="2026-07-19T19:50:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2Q06",
    )
    assert result.committed


def test_an_orphan_file_from_a_crashed_run_does_not_become_published_state(
    published: Path,
) -> None:
    """An untracked file left behind must not be swept into the next commit.

    The publisher stages exactly the artifacts it wrote, by name. A ``git add -A`` would
    commit whatever else happened to be in the directory -- an editor swap file, a core
    dump, a half-written event from an interrupted run -- into a public news ledger.
    """
    orphan = published / "events/2026/07/19/14/evt_01K0A2Z6RMTH7N4J9W8G5A2ZZZ.json"
    orphan.write_text('{"id": "orphan"}\n', encoding="utf-8")

    store = store_of(moved_corpus())
    ctx = build_context("2026-07-19T19:50:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q07")
    # The dirty-tree guard fires first, which is the correct behaviour: an unexplained file
    # in the ledger is a reason to stop, not something to publish around.
    with pytest.raises(PublicationAborted):
        publish(StoreSource(store), published, ctx, ranking_plans=ranking_plans(store.list_events()))

    orphan.unlink()
    result = publish_state(
        store_of(moved_corpus()),
        published,
        build_time="2026-07-19T19:55:00Z",
        build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2Q08",
    )
    assert result.committed
    assert not any("ZZZ" in path for path in tracked_files(published))


def test_an_interrupted_build_leaves_no_temporary_directory_behind(
    published: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Staging is a ``TemporaryDirectory``, so an abort cleans up after itself.

    A publisher that leaked a staging directory per failed batch would fill the disk of the
    machine that publishes the feed, which is a failure mode that only appears in
    production and only under sustained failure -- the worst combination.

    ``tempfile.tempdir`` is redirected at an empty directory owned by this test rather than
    inspecting the shared system temp dir. Globbing ``/tmp`` would make the assertion depend
    on every other process on the machine: a concurrent build elsewhere makes it fail, and --
    worse -- a real leak could be masked by someone else's cleanup landing between the two
    snapshots. Scoping the observation is what makes the result mean anything.

    ``tempfile.tempdir`` is patched directly because ``gettempdir()`` caches its answer on
    first call, so setting ``$TMPDIR`` here would arrive too late to have any effect.
    """
    import tempfile

    tmp_root = tmp_path / "staging-root"
    tmp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_root))
    assert not list(tmp_root.iterdir()), "staging root should start empty"

    events = moved_corpus()
    events[1]["status"] = "gossip"
    events[1]["last_updated"] = "2026-07-19T19:41:00Z"
    store = store_of(events)
    ctx = build_context("2026-07-19T19:45:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2Q09")
    with pytest.raises(PublicationAborted):
        publish(StoreSource(store), published, ctx, ranking_plans=ranking_plans(store.list_events()))

    leaked = sorted(p.name for p in tmp_root.iterdir())
    assert leaked == [], f"leaked staging directories: {leaked}"
