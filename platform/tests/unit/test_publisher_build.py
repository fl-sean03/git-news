"""The publication transaction, end to end, against a real git repository.

These are unit tests in the sense that they exercise one package with no store, no ranking
module and no network -- but they run real ``git`` and assert on real commits, because the
determinism guarantee is about what lands in the repository and nothing weaker can check it.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from gitnews.publisher.build import PublicationResult, StaticSource, publish
from gitnews.publisher.context import BuildContext
from gitnews.publisher.gitio import (
    GIT_CONFIG_OVERRIDES,
    NO_HOOKS_PATH,
    Artifact,
    PublicationAborted,
    commit_env,
    git_config_overrides,
    integrity_check,
    max_quote_chars,
    read_published_events,
    read_published_window,
    validate_artifacts,
)
from gitnews.publisher.manifest import empty_manifest
from gitnews.publisher.render import RankingPlan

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
def plans() -> dict[str, RankingPlan]:
    """A component breakdown for every event under test.

    The schema requires all thirteen contribution keys on every entry, and the publisher does
    not fabricate them: a guessed zero is indistinguishable from a measured zero. An event
    the ranking layer did not score cannot be ranked, and the gate says so.
    """
    return {"global": RankingPlan(GLOBAL_WEIGHTS, dict.fromkeys([EVT_A, EVT_B, EVT_C], COMPONENTS))}


def source(events: list[dict[str, Any]], **kwargs: Any) -> StaticSource:
    return StaticSource.of(
        events=events,
        corrections=kwargs.get("corrections", []),
        publishers=kwargs.get("publishers", [publisher()]),
    )


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        env=commit_env(context()),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def tree_bytes(repo: Path) -> dict[str, bytes]:
    """Every tracked-path file in the repository, by relative path."""
    return {
        str(p.relative_to(repo)): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file() and ".git" not in p.parts
    }


# --------------------------------------------------------------------------------------
# a first publication
# --------------------------------------------------------------------------------------


def test_first_publication_writes_the_whole_layout(
    temp_git_repo: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    result = publish(
        source([event(EVT_A)], corrections=[correction()]), temp_git_repo, ctx, ranking_plans=plans
    )

    assert result.committed is True
    written = set(result.written)
    assert "latest.md" in written
    assert "latest.json" in written
    assert "latest.jsonl" in written
    assert f"events/2026/07/19/15/{EVT_A}.json" in written
    assert "updates/2026/07/19/1900.jsonl" in written
    assert "rankings/global.json" in written
    assert "corrections/2026-07.jsonl" in written
    assert "sources/registry.json" in written
    assert "digests/daily/2026-07-19.md" in written


def test_first_publication_has_a_null_base_commit(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    """An empty repository is a normal first-publication state, not an error."""
    result = publish(source([event(EVT_A)]), temp_git_repo, ctx)
    assert result.base_commit is None
    manifest = json.loads((temp_git_repo / ctx.update_path).read_text())
    assert manifest["base_commit"] is None


def test_the_commit_subject_reports_the_batch(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    publish(source([event(EVT_A), event(EVT_B)]), temp_git_repo, ctx)
    assert git(temp_git_repo, "log", "-1", "--pretty=%s").strip() == "news: 2026-07-19T19:00Z +2"


def test_the_working_tree_is_clean_after_a_publication(
    temp_git_repo: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    """Everything the build wrote is committed. A leftover untracked file would abort the
    next build against a dirty tree."""
    publish(source([event(EVT_A)]), temp_git_repo, ctx, ranking_plans=plans)
    assert git(temp_git_repo, "status", "--porcelain").strip() == ""


# --------------------------------------------------------------------------------------
# determinism
# --------------------------------------------------------------------------------------


def test_two_builds_from_one_snapshot_are_byte_identical(
    tmp_path: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    """The Phase 1 exit gate (BUILD_PLAN 1.3), including the commit hash itself."""
    events = [event(EVT_A, importance=0.9), event(EVT_B, importance=0.3, status="disputed")]

    hashes = []
    trees = []
    for name in ("a", "b"):
        repo = tmp_path / name
        repo.mkdir()
        subprocess.run(
            ["git", "init", "-q", "-b", "main"],
            cwd=str(repo),
            env=commit_env(ctx),
            check=True,
        )
        result = publish(
            source(events, corrections=[correction()]), repo, ctx, ranking_plans=plans
        )
        hashes.append(result.commit)
        trees.append(tree_bytes(repo))

    assert trees[0] == trees[1]
    assert hashes[0] == hashes[1]
    assert hashes[0] is not None


def test_the_commit_hash_does_not_depend_on_local_git_config(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    """Identity and both dates come from BuildContext, and global config is /dev/null.

    Without that, two machines produce two hashes for one tree and the determinism gate
    silently depends on whose laptop ran it.
    """
    publish(source([event(EVT_A)]), temp_git_repo, ctx)
    author = git(temp_git_repo, "log", "-1", "--pretty=%an <%ae>%n%aI%n%cn <%ce>%n%cI").split("\n")
    assert author[0] == "GIT News Publisher <publisher@example.invalid>"
    assert author[1] == "2026-07-19T19:00:00+00:00"
    assert author[2] == "GIT News Publisher <publisher@example.invalid>"
    assert author[3] == "2026-07-19T19:00:00+00:00"


# --------------------------------------------------------------------------------------
# the no-changes rule
# --------------------------------------------------------------------------------------


def test_republishing_an_unchanged_store_makes_no_commit(
    temp_git_repo: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    """Views carry generated_at and build_id, so their bytes always differ. The manifest
    decides whether to commit, not the file diff -- otherwise the publisher would emit an
    empty-signal commit on every batch forever."""
    events = [event(EVT_A)]
    publish(source(events), temp_git_repo, ctx, ranking_plans=plans)
    first = git(temp_git_repo, "rev-parse", "HEAD").strip()

    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    result = publish(source(events), temp_git_repo, later, ranking_plans=plans)

    assert result.committed is False
    assert result.reason == "no changes in this batch"
    assert git(temp_git_repo, "rev-parse", "HEAD").strip() == first
    assert git(temp_git_repo, "status", "--porcelain").strip() == ""


def test_a_no_change_build_writes_nothing_at_all(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    publish(source([event(EVT_A)]), temp_git_repo, ctx)
    before = tree_bytes(temp_git_repo)

    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    publish(source([event(EVT_A)]), temp_git_repo, later)

    assert tree_bytes(temp_git_repo) == before


def test_publishing_into_an_empty_store_commits_nothing(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    result = publish(source([]), temp_git_repo, ctx)
    assert result.committed is False
    assert tree_bytes(temp_git_repo) == {}


# --------------------------------------------------------------------------------------
# the second build: what the diff says
# --------------------------------------------------------------------------------------


def _second_build(
    repo: Path, first: list[dict[str, Any]], second: list[dict[str, Any]], **kwargs: Any
) -> PublicationResult:
    publish(source(first), repo, context())
    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    return publish(source(second, **kwargs), repo, later)


def test_a_material_change_rewrites_only_that_event_file(temp_git_repo: Path) -> None:
    """Unchanged events keep the bytes -- and the provenance -- of the build that wrote them."""
    result = _second_build(
        temp_git_repo,
        [event(EVT_A), event(EVT_B)],
        [event(EVT_A, headline="A materially revised headline for the Kestrel event"), event(EVT_B)],
    )
    event_files = [p for p in result.written if p.startswith("events/")]
    assert event_files == [f"events/2026/07/19/15/{EVT_A}.json"]
    assert result.manifest["modified"] == [EVT_A]


def test_an_unchanged_event_keeps_its_original_build_id(temp_git_repo: Path) -> None:
    _second_build(
        temp_git_repo,
        [event(EVT_A), event(EVT_B)],
        [event(EVT_A, headline="A materially revised headline for the Kestrel event"), event(EVT_B)],
    )
    untouched = json.loads((temp_git_repo / f"events/2026/07/19/15/{EVT_B}.json").read_text())
    rewritten = json.loads((temp_git_repo / f"events/2026/07/19/15/{EVT_A}.json").read_text())
    assert untouched["provenance"]["build_id"] == "bld_01K0A2Z6RMTH7N4J9W8G5A2M8X"
    assert rewritten["provenance"]["build_id"] == "bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y"


def test_a_retraction_reaches_the_subject_as_a_bang(temp_git_repo: Path) -> None:
    result = _second_build(
        temp_git_repo, [event(EVT_A)], [event(EVT_A, status="retracted")]
    )
    assert result.manifest["retracted"] == [EVT_A]
    assert result.subject == "news: 2026-07-19T19:05Z !1"


def test_a_retracted_event_keeps_its_file(temp_git_repo: Path) -> None:
    """Retraction is a status, not a deletion (ADR-0008)."""
    _second_build(temp_git_repo, [event(EVT_A)], [event(EVT_A, status="retracted")])
    record = json.loads((temp_git_repo / f"events/2026/07/19/15/{EVT_A}.json").read_text())
    assert record["status"] == "retracted"
    assert record["last_change_type"] == "retracted"


def test_a_correction_record_makes_the_event_corrected(temp_git_repo: Path) -> None:
    result = _second_build(
        temp_git_repo,
        [event(EVT_A)],
        [event(EVT_A, summary="A corrected summary of the Kestrel Basin event.")],
        corrections=[correction(EVT_A)],
    )
    assert result.manifest["corrected"] == [EVT_A]
    assert result.manifest["modified"] == []
    assert result.subject == "news: 2026-07-19T19:05Z !1"


def test_corrections_accumulate_rather_than_truncate(temp_git_repo: Path) -> None:
    """Append-only. A build that rendered only its own batch would truncate the month."""
    publish(
        source([event(EVT_A)], corrections=[correction(EVT_A)]), temp_git_repo, context()
    )
    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    second = correction(EVT_B, "cor_01K0A2Z6RMTH7N4J9W8G5A2R5C", published_at="2026-07-19T19:02:00Z")
    publish(
        source(
            [event(EVT_A), event(EVT_B, last_updated="2026-07-19T19:02:00Z")],
            corrections=[correction(EVT_A), second],
        ),
        temp_git_repo,
        later,
    )
    rows = (temp_git_repo / "corrections/2026-07.jsonl").read_text().splitlines()
    assert len(rows) == 2  # noqa: PLR2004


def test_an_already_published_correction_does_not_re_correct(temp_git_repo: Path) -> None:
    """Re-listing every historical correction would re-classify the same event as corrected
    on every build for the rest of its life."""
    events = [event(EVT_A)]
    publish(source(events, corrections=[correction(EVT_A)]), temp_git_repo, context())
    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    result = publish(
        source(
            [event(EVT_A, headline="A later, unrelated revision to the Kestrel headline")],
            corrections=[correction(EVT_A)],
        ),
        temp_git_repo,
        later,
    )
    assert result.manifest["corrected"] == []
    assert result.manifest["modified"] == [EVT_A]


def test_leaving_the_window_is_removed_and_leaves_the_file_alone(temp_git_repo: Path) -> None:
    old = event(EVT_C, status="confirmed", last_updated="2026-07-19T18:00:00Z")
    publish(source([old, event(EVT_A)]), temp_git_repo, context())
    before = (temp_git_repo / f"events/2026/07/19/15/{EVT_C}.json").read_bytes()

    much_later = context(
        build_time="2026-07-23T19:00:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y"
    )
    result = publish(
        source([old, event(EVT_A, last_updated="2026-07-23T18:00:00Z")]), temp_git_repo, much_later
    )

    assert result.manifest["removed"] == [EVT_C]
    assert "-1" in (result.subject or "")
    assert (temp_git_repo / f"events/2026/07/19/15/{EVT_C}.json").read_bytes() == before
    listed = [e["id"] for e in json.loads((temp_git_repo / "latest.json").read_text())["events"]]
    assert listed == [EVT_A]


def test_a_metadata_only_batch_commits_without_a_symbol(temp_git_repo: Path) -> None:
    result = _second_build(
        temp_git_repo, [event(EVT_A, slug="before")], [event(EVT_A, slug="after")]
    )
    assert result.committed is True
    assert result.manifest["metadata_only"] == [EVT_A]
    assert result.subject == "news: 2026-07-19T19:05Z"


def test_base_commit_brackets_the_batch(temp_git_repo: Path) -> None:
    """A consumer can `git diff` exactly this batch without guessing at parentage."""
    first = publish(source([event(EVT_A)]), temp_git_repo, context())
    result = _second_build_from(temp_git_repo)
    assert result.base_commit == first.commit


def _second_build_from(repo: Path) -> PublicationResult:
    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    return publish(
        source([event(EVT_A, headline="A revised headline for the Kestrel Basin event")]),
        repo,
        later,
    )


def test_the_registry_is_not_rewritten_when_publishers_are_unchanged(
    temp_git_repo: Path,
) -> None:
    """It carries generated_at, so a fresh render is never byte-identical. Left alone, every
    commit would carry a one-line timestamp diff on a file nobody touched."""
    result = _second_build(
        temp_git_repo,
        [event(EVT_A)],
        [event(EVT_A, headline="A materially revised headline for the Kestrel event")],
    )
    assert "sources/registry.json" not in result.written


def test_the_registry_is_rewritten_when_a_publisher_is_added(temp_git_repo: Path) -> None:
    publish(source([event(EVT_A)]), temp_git_repo, context())
    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    result = publish(
        StaticSource.of(
            events=[event(EVT_A, headline="A materially revised headline for the Kestrel event")],
            publishers=[
                publisher(),
                publisher("pub_01K0A2Z6RMTH7N4J9W8G5A2Q2Y", name="Meridian Wire Service", country="XB"),
            ],
        ),
        temp_git_repo,
        later,
    )
    assert "sources/registry.json" in result.written


def test_the_daily_digest_carries_no_build_stamp(temp_git_repo: Path, ctx: BuildContext) -> None:
    """A `Generated 19:00 UTC, build bld_...` line would rewrite the day's digest on every
    batch whether or not anything happened that day."""
    publish(source([event(EVT_A)]), temp_git_repo, ctx)
    digest = (temp_git_repo / "digests/daily/2026-07-19.md").read_text()
    assert ctx.build_id not in digest
    assert "19:00 UTC" not in digest


# --------------------------------------------------------------------------------------
# the gate: nothing invalid enters the repository
# --------------------------------------------------------------------------------------


def test_an_invalid_artifact_aborts_and_writes_nothing(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    """'Invalid artifacts cannot enter the main branch' (README line 823) as a property."""
    broken = event(EVT_A, status="not-a-real-status")
    with pytest.raises(PublicationAborted, match="schema validation"):
        publish(source([broken]), temp_git_repo, ctx)
    assert tree_bytes(temp_git_repo) == {}
    assert git(temp_git_repo, "status", "--porcelain").strip() == ""


def test_an_abort_leaves_an_existing_repository_untouched(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    publish(source([event(EVT_A)]), temp_git_repo, ctx)
    before = tree_bytes(temp_git_repo)
    head = git(temp_git_repo, "rev-parse", "HEAD").strip()

    later = context(build_time="2026-07-19T19:05:00Z", build_id="bld_01K0A2Z6RMTH7N4J9W8G5A2M9Y")
    with pytest.raises(PublicationAborted):
        publish(source([event(EVT_A, topics=["not-a-topic"])]), temp_git_repo, later)

    assert tree_bytes(temp_git_repo) == before
    assert git(temp_git_repo, "rev-parse", "HEAD").strip() == head


def test_validation_reports_every_failure_not_the_first() -> None:
    """A build that reported one error per run would turn forty bad files into forty builds."""
    with pytest.raises(PublicationAborted) as excinfo:
        validate_artifacts(
            [
                Artifact("latest.json", json.dumps({"nope": 1}) + "\n", "latest"),
                Artifact("sources/registry.json", json.dumps({"nope": 1}) + "\n", "source-registry"),
            ]
        )
    assert "2 artifact(s) failed" in str(excinfo.value)


def test_a_dirty_working_tree_aborts(temp_git_repo: Path, ctx: BuildContext) -> None:
    (temp_git_repo / "stray.txt").write_text("uncommitted work\n")
    with pytest.raises(PublicationAborted, match="dirty working tree"):
        publish(source([event(EVT_A)]), temp_git_repo, ctx)


def test_integrity_check_rejects_counts_that_disagree_with_arrays(ctx: BuildContext) -> None:
    manifest = empty_manifest(ctx)
    manifest["added"] = [EVT_A]  # counts left at zero
    with pytest.raises(PublicationAborted, match="counts.added"):
        integrity_check([], manifest, ctx)


def test_integrity_check_rejects_an_event_in_two_buckets(ctx: BuildContext) -> None:
    manifest = empty_manifest(ctx)
    for bucket in ("added", "modified"):
        manifest[bucket] = [EVT_A]
        manifest["counts"][bucket] = 1
    with pytest.raises(PublicationAborted, match="classified as both"):
        integrity_check([], manifest, ctx)


def test_integrity_check_rejects_a_misplaced_event_file(ctx: BuildContext) -> None:
    from gitnews.publisher.render import render_event_file

    artifact = Artifact("events/2026/07/19/09/" + EVT_A + ".json", render_event_file(event(), ctx), "event")
    with pytest.raises(PublicationAborted, match="first_seen implies"):
        integrity_check([artifact], empty_manifest(ctx), ctx)


def test_integrity_check_rejects_an_unlabelled_record(ctx: BuildContext) -> None:
    """A fixture build that emitted one unlabelled record would put synthetic news in a
    public repository with nothing marking it as synthetic."""
    from gitnews.publisher.render import render_latest_json

    text = render_latest_json([event()], ctx).replace('"fixture"', '"live"')
    with pytest.raises(PublicationAborted, match="data_status"):
        integrity_check([Artifact("latest.json", text, "latest")], empty_manifest(ctx), ctx)


def test_integrity_check_rejects_fixture_markdown_without_a_banner(ctx: BuildContext) -> None:
    artifact = Artifact("latest.md", "# Latest\n\nsome events\n", None)
    with pytest.raises(PublicationAborted, match="synthetic-data banner"):
        integrity_check([artifact], empty_manifest(ctx), ctx)


def test_integrity_check_rejects_duplicate_output_paths(ctx: BuildContext) -> None:
    artifact = Artifact("latest.jsonl", "\n", None)
    with pytest.raises(PublicationAborted, match="more than one renderer"):
        integrity_check([artifact, artifact], empty_manifest(ctx), ctx)


# --------------------------------------------------------------------------------------
# reading previously published state
# --------------------------------------------------------------------------------------


def test_previous_state_is_read_back_from_the_repository(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    publish(source([event(EVT_A), event(EVT_B)]), temp_git_repo, ctx)
    assert sorted(read_published_events(temp_git_repo)) == sorted([EVT_A, EVT_B])
    assert sorted(read_published_window(temp_git_repo)) == sorted([EVT_A, EVT_B])


def test_previous_state_of_an_empty_repository_is_empty(temp_git_repo: Path) -> None:
    assert read_published_events(temp_git_repo) == {}
    assert read_published_window(temp_git_repo) == []


def test_publishing_is_idempotent_across_a_restart(
    temp_git_repo: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    """The publisher holds no state between runs; everything it needs is in the repository."""
    events = [event(EVT_A), event(EVT_B, status="disputed")]
    publish(source(events), temp_git_repo, ctx, ranking_plans=plans)
    snapshot = tree_bytes(temp_git_repo)

    for offset, minute in enumerate(("19:05", "19:10", "19:15"), start=1):
        later = context(
            build_time=f"2026-07-19T{minute}:00Z",
            build_id=f"bld_01K0A2Z6RMTH7N4J9W8G5A2M9{offset}",
        )
        result = publish(source(events), temp_git_repo, later, ranking_plans=plans)
        assert result.committed is False
    assert tree_bytes(temp_git_repo) == snapshot


# --------------------------------------------------------------------------------------
# git hooks -- --no-verify is not enough
# --------------------------------------------------------------------------------------


def install_hook(repo: Path, name: str, body: str) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / name
    hook.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    hook.chmod(0o755)


def test_a_prepare_commit_msg_hook_cannot_rewrite_the_commit(
    tmp_path: Path, ctx: BuildContext, plans: dict[str, RankingPlan]
) -> None:
    """`--no-verify` does not skip `prepare-commit-msg`; `core.hooksPath` is what does.

    The hook runs before --no-verify takes effect and may rewrite the message wholesale. An
    identical tree then produces a different commit hash and the ledger's own commit message
    silently carries text the publisher did not write -- in a product whose entire claim is
    that the commit history is the record.
    """
    hashes: list[str | None] = []
    messages: list[str] = []
    for name, hooked in (("clean", False), ("hooked", True)):
        repo = tmp_path / name
        repo.mkdir()
        subprocess.run(
            ["git", "init", "-q", "-b", "main"], cwd=str(repo), env=commit_env(ctx), check=True
        )
        if hooked:
            install_hook(
                repo,
                "prepare-commit-msg",
                'echo "INJECTED BY A LOCAL HOOK" >> "$1"',
            )
        result = publish(source([event(EVT_A)]), repo, ctx, ranking_plans=plans)
        hashes.append(result.commit)
        messages.append(git(repo, "log", "-1", "--pretty=%B"))

    assert "INJECTED BY A LOCAL HOOK" not in messages[1]
    assert messages[0] == messages[1]
    assert hashes[0] == hashes[1]
    assert hashes[0] is not None


def test_the_hook_path_is_pinned_on_every_git_invocation() -> None:
    """Pinned as a `-c` override, so it covers `add` and `status` as well as `commit`."""
    assert f"core.hooksPath={NO_HOOKS_PATH}" in GIT_CONFIG_OVERRIDES
    args = git_config_overrides()
    assert args.count("-c") == len(GIT_CONFIG_OVERRIDES)
    assert f"core.hooksPath={NO_HOOKS_PATH}" in args
    assert not Path(NO_HOOKS_PATH).exists()


def test_a_pre_commit_hook_cannot_abort_the_publication(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    install_hook(temp_git_repo, "pre-commit", "exit 1")
    assert publish(source([event(EVT_A)]), temp_git_repo, ctx).committed


# --------------------------------------------------------------------------------------
# the quotation gate (guide 25.1) -- a legal limit with code behind it
# --------------------------------------------------------------------------------------


def quoting_event(quotes: list[str], source_id: str = SRC_A, **overrides: Any) -> dict[str, Any]:
    """One event whose claims quote `source_id`, one claim per quote."""
    # 23 fixed characters plus a 3-digit counter: a ULID is exactly 26 Crockford base32
    # characters and the schema enforces it, so the ids have to be real ones.
    claims = [
        claim(
            f"clm_01K0A2Z6RMTH7N4J9W8G5A2{index:03d}",
            evidence=[{"source_id": source_id, "stance": "supports", "quote": text}],
        )
        for index, text in enumerate(quotes, start=100)
    ]
    return event(EVT_A, claims=claims, **overrides)


def event_artifact(record: dict[str, Any], ctx: BuildContext) -> Artifact:
    from gitnews.publisher.render import event_path, render_event_file

    return Artifact(event_path(record), render_event_file(record, ctx), "event")


def test_a_single_over_long_quote_is_refused(ctx: BuildContext) -> None:
    record = quoting_event(["x" * (max_quote_chars() + 1)])
    with pytest.raises(PublicationAborted, match="the schema ceiling is"):
        integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)


def test_quotes_chunked_across_claims_are_refused(ctx: BuildContext) -> None:
    """The hole a per-quote cap alone leaves open.

    Forty claims each quoting 300 legal characters of one document republish 12,000
    contiguous characters of it, one chunk at a time, and every record validates against the
    schema. "GIT News does not republish full articles" was a sentence with no code behind
    it; this is the code.
    """
    record = quoting_event(["y" * max_quote_chars()] * 40)
    from gitnews.schemas import validate_or_raise

    validate_or_raise(record, "event")  # every individual quote is legal
    with pytest.raises(PublicationAborted, match="across all claims"):
        integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)


def test_quotation_within_the_limit_publishes(ctx: BuildContext) -> None:
    record = quoting_event(["a" * 100, "b" * 100, "c" * 100])
    integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)


def test_the_aggregate_is_per_source_not_per_event(ctx: BuildContext) -> None:
    """Two documents, each quoted to its own limit, is not a violation of either."""
    from gitnews.publisher.render import event_path, render_event_file

    claims = [
        claim("clm_01K0A2Z6RMTH7N4J9W8G5A2A11", evidence=[{"source_id": SRC_A, "stance": "supports", "quote": "a" * 300}]),
        claim("clm_01K0A2Z6RMTH7N4J9W8G5A2A22", evidence=[{"source_id": SRC_B, "stance": "supports", "quote": "b" * 300}]),
    ]
    record = event(EVT_A, claims=claims)
    integrity_check(
        [Artifact(event_path(record), render_event_file(record, ctx), "event")],
        empty_manifest(ctx),
        ctx,
    )


def test_a_documents_own_lower_limit_takes_precedence(ctx: BuildContext) -> None:
    """`quotation_limit` lives on the SourceDocument, not on the embedded source.

    So it can only be enforced when the caller can supply it -- and when it can, it binds.
    """
    record = quoting_event(["z" * 200])
    policies = {SRC_A: {"quotation_limit": 120, "redistribution": "quote_limited"}}

    integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)
    with pytest.raises(PublicationAborted, match="quotation_limit is 120"):
        integrity_check(
            [event_artifact(record, ctx)], empty_manifest(ctx), ctx, source_policies=policies
        )


def test_a_document_that_permits_no_redistribution_cannot_be_quoted(ctx: BuildContext) -> None:
    record = quoting_event(["z" * 50])
    for redistribution in ("none", "metadata_only"):
        policies = {SRC_A: {"quotation_limit": 0, "redistribution": redistribution}}
        with pytest.raises(PublicationAborted, match="permits no quotation"):
            integrity_check(
                [event_artifact(record, ctx)], empty_manifest(ctx), ctx, source_policies=policies
            )


def test_publish_refuses_an_over_quoting_batch_and_writes_nothing(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    """End to end: the gate is in the publication path, not only in a helper."""
    record = quoting_event(["y" * max_quote_chars()] * 40)
    with pytest.raises(PublicationAborted, match="across all claims"):
        publish(source([record]), temp_git_repo, ctx)
    assert tree_bytes(temp_git_repo) == {}
    assert read_published_events(temp_git_repo) == {}


def test_publish_resolves_per_document_limits_from_the_store(
    temp_git_repo: Path, ctx: BuildContext
) -> None:
    """A store that can supply source documents gets the stricter per-document limit."""
    record = quoting_event(["z" * 200])
    document = {"id": SRC_A, "quotation_limit": 120, "redistribution": "quote_limited"}

    assert publish(StaticSource.of(events=[record], publishers=[publisher()]), temp_git_repo, ctx).committed

    other = temp_git_repo.parent / "strict"
    other.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(other), env=commit_env(ctx), check=True)
    with pytest.raises(PublicationAborted, match="quotation_limit is 120"):
        publish(
            StaticSource.of(
                events=[record], publishers=[publisher()], source_documents=[document]
            ),
            other,
            ctx,
        )


def test_the_ceiling_is_read_from_the_schema_not_restated() -> None:
    """The gate and the frozen contract cannot drift (guide 8.6)."""
    from gitnews.schemas import load_schema

    declared = load_schema("claim")["$defs"]["Evidence"]["properties"]["quote"]["maxLength"]
    assert max_quote_chars() == declared == 300


# --------------------------------------------------------------------------------------
# id uniqueness inside an event -- what the id sort keys rely on
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("array", "field", "value"),
    [
        ("entities", "name", "Second Name"),
        ("sources", "title", "A different title"),
        ("claims", "text", "A different claim text."),
    ],
)
def test_duplicate_ids_inside_an_event_are_refused(
    array: str, field: str, value: str, ctx: BuildContext
) -> None:
    """`uniqueItems` compares whole objects, so a shared id with a differing field validates.

    The renderer sorts all three arrays by `id`, and that order is only total if ids are
    unique. The store checks uniqueness for publishers, source documents and corrections --
    never inside an event -- and the publisher is the last gate before the public record.
    """
    from gitnews.schemas import validate_or_raise

    base = event(EVT_A)
    first = dict(base[array][0])
    record = event(EVT_A, **{array: [first, {**first, field: value}]})

    validate_or_raise(record, "event")
    with pytest.raises(PublicationAborted, match=f"{array}\\[\\] has 2 entries with id"):
        integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)


def test_evidence_must_cite_a_source_the_event_carries(ctx: BuildContext) -> None:
    """claim.schema.json says this is checked in the publication gate. Now it is.

    It is also a precondition for the quotation gate, which has to attribute every quote to
    a document before it can look up that document's limit.
    """
    record = quoting_event(["ok"], source_id="src_01K0A2Z6RMTH7N4J9W8G5A2ZZZ")
    with pytest.raises(PublicationAborted, match="not in the event's sources"):
        integrity_check([event_artifact(record, ctx)], empty_manifest(ctx), ctx)
