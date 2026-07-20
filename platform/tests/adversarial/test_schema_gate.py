"""The publication gate: invalid in, nothing out (guide §16.3, §26.2).

README line 823: *"Published files are validated against their JSON Schemas before commit.
Invalid artifacts cannot enter the main branch."* That sentence has a precise operational
meaning, and it is stronger than "the build fails":

    if any artifact is invalid, the repository is **byte-for-byte unchanged** --
    no partial write, no orphan file, no commit, no staged index entry.

A publisher that wrote nine good files and then discovered a bad tenth would leave a
repository that is neither the old state nor the new one. Every consumer's next ``git pull``
would deliver a ledger that never existed, and the failure would be invisible from inside
the build, because each of the nine files it wrote was fine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gitnews.publisher import PublicationAborted, publish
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
    tree_bytes,
)

pytestmark = pytest.mark.adversarial


def snapshot(repo: Path) -> dict[str, Any]:
    """Everything that must not move: working tree bytes, HEAD, index, and reflog."""
    return {
        "tree": tree_bytes(repo),
        "head": git(repo, "rev-parse", "--verify", "HEAD").strip(),
        "status": git(repo, "status", "--porcelain"),
        "index": git(repo, "ls-files", "--stage"),
        "log": git(repo, "log", "--format=%H %s"),
    }


def corrupt(event: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    record = json.loads(json.dumps(event))
    record.update(overrides)
    return record


def store_with(events: list[dict[str, Any]]) -> FixtureStore:
    """A store holding ``events`` verbatim, with validation switched off.

    ``validate=False`` is the whole point: the store's own loader would reject these
    records, so a test that went through it could never reach the publisher's gate. This
    simulates the real risk -- a *generated* record that is invalid, produced downstream of
    any input validation (guide §16.3 step 4).
    """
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
        corrections=[],
        validate=False,
    )


@pytest.fixture
def populated(tmp_path: Path) -> Path:
    """A repository with one good publication already committed."""
    repo = init_repo(tmp_path / "ledger")
    result = publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    assert result.committed
    return repo


def corrupted_corpus(field: str, value: Any) -> list[dict[str, Any]]:
    """The corpus with one event materially changed *and* corrupted in ``field``.

    The material change is not decoration. An event whose only difference is an ignored
    field is not classified, so its file is never re-rendered and never reaches the gate --
    the build would return "no changes" and the test would pass while proving nothing. The
    corruption is applied after the material change so it always wins.
    """
    events = [dict(e) for e in corpus_store().list_events()]
    overrides: dict[str, Any] = {
        "summary": "A materially changed summary, so this event is certain to be re-rendered.",
        "last_updated": "2026-07-19T19:45:00Z",
    }
    overrides[field] = value
    events[0] = corrupt(events[0], **overrides)
    return events


def attempt(repo: Path, events: list[dict[str, Any]], expect: type[BaseException]) -> None:
    """Try to publish ``events``. Must raise ``expect``."""
    store = store_with(events)
    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H01")
    with pytest.raises(expect):
        publish(
            StoreSource(store),
            repo,
            ctx,
            ranking_plans=ranking_plans(store.list_events()),
        )


@pytest.mark.parametrize(
    "field,value,why",
    [
        ("status", "gossip", "status outside the EventStatus enum"),
        ("importance", 1.5, "score above 1"),
        ("importance", -0.2, "negative score"),
        ("id", "evt_not-a-ulid", "identifier that does not match ID_RE"),
        ("locations", ["Valdenia"], "location as a display name, not an ISO code"),
        ("topics", ["gossip"], "topic outside the published vocabulary"),
        ("language", "english", "language that is not a BCP 47 tag"),
        ("version", 0, "version below the schema minimum"),
        ("headline", "", "empty headline"),
        ("independent_source_count", -1, "negative source count"),
    ],
)
def test_an_invalid_event_aborts_and_leaves_the_repository_untouched(
    populated: Path, field: str, value: Any, why: str
) -> None:
    before = snapshot(populated)
    attempt(populated, corrupted_corpus(field, value), PublicationAborted)
    assert snapshot(populated) == before, f"the repository moved after an abort on {why}"


@pytest.mark.parametrize(
    "field,value,why",
    [
        ("first_seen", "2026-07-19 14:05:00", "timestamp that is not RFC 3339 with Z"),
        ("last_updated", "2026-07-19T14:05:00.123Z", "fractional seconds"),
        ("first_seen", "", "empty timestamp"),
        ("confidence", "high", "confidence as a string"),
        ("entities", [{"name": "Valdenia"}], "entity missing its required id"),
        ("claims", [{"id": "clm_1"}], "claim missing every required field"),
        ("sources", "not-a-list", "sources as a string"),
        ("topics", None, "null where an array is required"),
    ],
)
def test_a_malformed_record_fails_hard_and_writes_nothing(
    populated: Path, field: str, value: Any, why: str
) -> None:
    """Some corruptions are caught before the schema gate, by ``core`` or by a renderer.

    A malformed timestamp is parsed while selecting the active window; a claim with no
    ``id`` is sorted while normalizing the event. Both are upstream of validation, so they
    raise their own exception rather than
    :class:`~gitnews.publisher.gitio.PublicationAborted`. Failing earlier is strictly
    better, and the exception class is not the guarantee -- **no input, however malformed,
    may produce a partial write** is. That is what is asserted: something raised, and the
    repository is byte-for-byte where it was.
    """
    before = snapshot(populated)
    store = store_with(corrupted_corpus(field, value))
    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H08")
    with pytest.raises(Exception):  # noqa: B017 -- the class is not the property
        publish(
            StoreSource(store),
            populated,
            ctx,
            ranking_plans=ranking_plans(store.list_events()),
        )
    assert snapshot(populated) == before, f"the repository moved after failing on {why}"


def test_an_abort_into_an_empty_repository_leaves_no_files(tmp_path: Path) -> None:
    """The first-publication case, where there is no previous state to fall back to.

    A partial write here is worse than elsewhere: the repository has no commit, so there is
    nothing to ``git checkout`` back to and the orphan files are indistinguishable from a
    successful build.
    """
    repo = init_repo(tmp_path / "ledger")
    attempt(repo, corrupted_corpus("status", "gossip"), PublicationAborted)

    assert tree_bytes(repo) == {}
    assert git(repo, "status", "--porcelain").strip() == ""
    assert git(repo, "ls-files").strip() == ""


def test_the_abort_names_every_failure_at_once(populated: Path) -> None:
    """One build, one complete report.

    A gate that raised on the first bad record would turn a schema mismatch across forty
    event files into forty builds. Two events are corrupted differently and both must be
    named.
    """
    events = corrupted_corpus("status", "gossip")
    events[1] = corrupt(
        events[1],
        importance=4.0,
        summary="Also materially changed, so this event is re-rendered too.",
        last_updated="2026-07-19T19:46:00Z",
    )

    store = store_with(events)
    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H02")
    with pytest.raises(PublicationAborted) as raised:
        publish(
            StoreSource(store),
            repo := populated,
            ctx,
            ranking_plans=ranking_plans(store.list_events()),
        )
    assert repo is populated
    message = str(raised.value)
    assert str(events[0]["id"]) in message
    assert str(events[1]["id"]) in message


def test_a_dirty_working_tree_aborts_before_anything_is_written(populated: Path) -> None:
    """Publishing over uncommitted work would destroy it, and the diff would blame the
    publisher for changes it did not make.

    The store is given a real change as well, so the build actually reaches the
    transaction. Without one it would stop at "no changes in this batch" -- also leaving
    the tree alone, but for a reason that has nothing to do with the dirty-tree guard.
    """
    (populated / "latest.md").write_text("hand-edited\n", encoding="utf-8")
    dirty = snapshot(populated)
    assert dirty["status"].strip(), "the working tree should be dirty for this test"

    moved = [dict(e) for e in corpus_store().list_events()]
    moved[0] = corrupt(
        moved[0],
        summary="A material change, so the build reaches the transaction.",
        last_updated="2026-07-19T19:50:00Z",
    )
    store = store_with(moved)
    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H03")
    with pytest.raises(PublicationAborted):
        publish(
            StoreSource(store),
            populated,
            ctx,
            ranking_plans=ranking_plans(store.list_events()),
        )

    assert snapshot(populated) == dirty


def test_a_valid_build_still_succeeds_after_an_abort(populated: Path) -> None:
    """The gate must reject bad data, not poison the repository against good data.

    A publisher that left a stale staging directory, a lock, or a half-written index would
    pass every abort test above and then fail the next real publication -- which is the
    failure an operator actually meets.
    """
    attempt(populated, corrupted_corpus("status", "gossip"), PublicationAborted)

    moved = [dict(e) for e in corpus_store().list_events()]
    moved[0] = corrupt(
        moved[0],
        headline="Kestrel Port Authority reopens the northern transhipment berth",
        version=int(moved[0]["version"]) + 1,
        last_updated="2026-07-19T20:00:00Z",
    )
    store = store_with(moved)
    ctx = build_context("2026-07-19T20:05:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H04")
    result = publish(
        StoreSource(store),
        populated,
        ctx,
        ranking_plans=ranking_plans(store.list_events()),
    )
    assert result.committed
    assert git(populated, "status", "--porcelain").strip() == ""


def test_a_store_record_cannot_mislabel_itself_as_live(populated: Path) -> None:
    """BUILD_PLAN 2.10, defended in the safe direction.

    A store record claiming ``data_status: "live"`` inside a fixture build must not be able
    to publish itself as real news. The build context is authoritative and re-stamps the
    field, so the published artifact is labelled ``fixture`` regardless of what the store
    said. That is the correct precedence: the mistake this rejects -- synthetic data
    published unlabelled -- is unrecoverable once it is in a public repository, while the
    inverse mistake merely over-labels.
    """
    store = store_with(corrupted_corpus("data_status", "live"))
    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H05")
    result = publish(
        StoreSource(store),
        populated,
        ctx,
        ranking_plans=ranking_plans(store.list_events()),
    )
    assert result.committed
    for path, payload in tree_bytes(populated).items():
        if path.endswith(".json") or path.endswith(".jsonl"):
            assert b'"live"' not in payload, f"{path} carries a live label"


def test_the_gate_rejects_an_artifact_whose_label_disagrees_with_the_build() -> None:
    """The integrity check itself, exercised directly.

    The publisher's renderers stamp ``data_status`` from the context, so no store record
    can reach the gate mislabelled -- which means the check above it can only be tested by
    calling it. A guard that cannot be reached through the front door still has to work:
    it is the last thing standing between a renderer bug and synthetic news published as
    real.
    """
    from gitnews.publisher.gitio import Artifact, integrity_check
    from gitnews.publisher.manifest import empty_manifest

    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H06")
    manifest = empty_manifest(ctx)
    mislabelled = Artifact(
        path="rankings/global.json",
        text=json.dumps(
            {
                "schema_version": "0.1.0",
                "generated_at": ctx.build_time,
                "build_id": ctx.build_id,
                "data_status": "live",
                "profile": "global",
                "weights": {},
                "entries": [],
            }
        )
        + "\n",
        # Declared, because `integrity_check` skips the label check on artifacts with no
        # schema. That is worth knowing: `latest.jsonl` and every `.md` artifact are
        # declared schema-less, so their records never reach this check -- the Markdown
        # banner rule below is what covers them.
        schema="ranking",
    )
    with pytest.raises(PublicationAborted):
        integrity_check([mislabelled], manifest, ctx)


def test_the_gate_rejects_fixture_markdown_without_a_banner() -> None:
    """A synthetic Markdown artifact with no banner is the BUILD_PLAN 2.10 hazard itself."""
    from gitnews.publisher.gitio import Artifact, integrity_check
    from gitnews.publisher.manifest import empty_manifest

    ctx = build_context("2026-07-19T20:00:00Z", "bld_01K0A2Z6RMTH7N4J9W8G5A2H07")
    unbannered = Artifact(path="latest.md", text="# Latest\n\nSome events.\n", schema=None)
    with pytest.raises(PublicationAborted):
        integrity_check([unbannered], empty_manifest(ctx), ctx)
