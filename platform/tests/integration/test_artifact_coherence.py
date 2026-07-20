"""Cross-artifact coherence: does one build's output agree with itself? (guide §23.2)

Every other suite checks an artifact against its schema or against the store. This one
checks artifacts against *each other*. A build can emit files that are individually valid,
individually correct against their inputs, and collectively contradictory -- and nothing in
a per-file test can see it, because no per-file test ever holds two files at once.

Both failures this file was written to catch were of exactly that kind: neither breaks a
schema, neither breaks a unit test, and both are visible the moment you open two artifacts
side by side.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from gitnews.publisher import change_type_of
from gitnews.store import ScenarioTimeline

from .ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    init_repo,
    publish_state,
    scenario_timeline,
    tracked_files,
)

#: Markdown inline links, excluding image syntax. Anchors and absolute URLs are filtered
#: at the call site rather than in the pattern, which keeps the pattern readable.
_LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return init_repo(tmp_path / "ledger")


def read_json(repo: Path, path: str) -> dict:
    return json.loads((repo / path).read_text(encoding="utf-8"))


def test_latest_agrees_with_the_event_files_on_last_change_type(repo: Path) -> None:
    """One build, one classification, three artifacts that must all report it.

    ``last_change_type`` is derived, not authored (BUILD_PLAN 2.4b): the manifest is
    authoritative and the event file caches it. ``latest.json`` is a projection of the
    event, so it has to carry the projected value and not whatever the store happened to
    hold -- a consumer filtering the feed by change type is filtering on the event's state,
    and the two disagreeing means the filter returns the wrong events.
    """
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    feed = {
        summary["id"]: summary["last_change_type"]
        for summary in read_json(repo, "latest.json")["events"]
    }
    files = {}
    for path in tracked_files(repo):
        if path.startswith("events/"):
            record = read_json(repo, path)
            files[str(record["id"])] = record.get("last_change_type")

    disagreements = {
        event_id: (feed[event_id], files[event_id])
        for event_id in feed
        if event_id in files and feed[event_id] != files[event_id]
    }
    assert not disagreements, (
        "latest.json and the event files disagree on last_change_type "
        "(feed, file): " + repr(disagreements)
    )


def test_latest_agrees_with_the_manifest_on_this_batchs_change_types(repo: Path) -> None:
    """For events this batch classified, the feed must report the manifest's answer."""
    result = publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    for summary in read_json(repo, "latest.json")["events"]:
        declared = change_type_of(result.manifest, summary["id"])
        if declared is not None:
            assert summary["last_change_type"] == declared, (
                f"{summary['id']}: manifest says {declared!r}, latest.json says "
                f"{summary['last_change_type']!r}"
            )


def test_change_type_stays_coherent_across_the_whole_replay(
    repo: Path, timeline: ScenarioTimeline
) -> None:
    """Including for events this batch did *not* touch.

    The harder half. An event classified ``confirmed`` three builds ago and untouched since
    must still read ``confirmed`` in today's feed -- not ``added``, and not whatever the
    store was last written with.
    """
    for step, store in timeline.replay():
        publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        feed = {
            summary["id"]: summary["last_change_type"]
            for summary in read_json(repo, "latest.json")["events"]
        }
        for path in tracked_files(repo):
            if not path.startswith("events/"):
                continue
            record = read_json(repo, path)
            event_id = str(record["id"])
            if event_id in feed:
                assert feed[event_id] == record.get("last_change_type"), (
                    f"{step.filename}: {event_id} reads "
                    f"{feed[event_id]!r} in latest.json and "
                    f"{record.get('last_change_type')!r} in its own file"
                )


def test_every_markdown_link_resolves_inside_the_repository(repo: Path) -> None:
    """A relative link in a nested artifact is relative to *that* file.

    ``latest.md`` sits at the root, so ``events/...`` resolves. ``digests/daily/X.md`` sits
    three levels down, where the same string points at ``digests/daily/events/...`` and
    404s. Every link in every digest was broken, and no schema, no unit test and no byte
    comparison could see it, because each file was individually correct.

    Links into GitHub's ``../../commits/main/...`` history view deliberately leave the
    repository and are excluded.
    """
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    # The ledger repository carries its own top-level docs; a freshly published temp repo
    # does not. Created after publishing so the transaction still saw a clean tree.
    for name in ("STATUS.md", "README.md"):
        (repo / name).write_text("placeholder\n", encoding="utf-8")

    broken: list[str] = []
    for path in tracked_files(repo):
        if not path.endswith(".md"):
            continue
        source = repo / path
        for target in _LINK.findall(source.read_text(encoding="utf-8")):
            if target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            if "commits/main/" in target:  # the GitHub history view, outside the tree
                continue
            resolved = (source.parent / target).resolve()
            if not resolved.exists():
                broken.append(f"{path} -> {target}")
    assert not broken, "unresolvable links in generated Markdown: " + repr(broken)


def test_the_digest_links_at_the_same_events_the_feed_does(repo: Path) -> None:
    """The digest and ``latest.md`` are two renderings of one day's events."""
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    digest = (repo / "digests/daily/2026-07-19.md").read_text(encoding="utf-8")
    feed_ids = [s["id"] for s in read_json(repo, "latest.json")["events"]]
    assert [event_id for event_id in feed_ids if event_id in digest] == feed_ids


def test_the_feed_and_the_registry_agree_on_every_publisher(repo: Path) -> None:
    """Each embedded source names a publisher the registry actually lists (ADR-0009).

    Denormalized copies are regenerated from the registry on every build, so a source
    naming a publisher the registry does not carry means the two artifacts were written
    from different views of the world.
    """
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    registry = {
        str(publisher["id"]): publisher
        for publisher in read_json(repo, "sources/registry.json")["publishers"]
    }
    for path in tracked_files(repo):
        if not path.startswith("events/"):
            continue
        for source in read_json(repo, path)["sources"]:
            publisher = registry.get(str(source["publisher_id"]))
            assert publisher is not None, f"{path}: {source['publisher_id']} not in registry"
            assert source["publisher_name"] == publisher["name"]
            assert source["reliability_tier"] == publisher["reliability_tier"]


def test_every_artifact_of_one_build_carries_that_builds_identity(repo: Path) -> None:
    """``build_id`` and ``generated_at`` must not vary within a single publication."""
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    stamped = [
        read_json(repo, "latest.json"),
        read_json(repo, "rankings/global.json"),
        json.loads((repo / "updates/2026/07/19/1900.jsonl").read_text(encoding="utf-8")),
    ]
    for record in stamped:
        assert record["build_id"] == GOLDEN_BUILD_ID
    assert stamped[0]["generated_at"] == GOLDEN_BUILD_TIME
    assert stamped[1]["generated_at"] == GOLDEN_BUILD_TIME
    assert stamped[2]["published_at"] == GOLDEN_BUILD_TIME

    for path in tracked_files(repo):
        if path.startswith("events/"):
            record = read_json(repo, path)
            assert record["provenance"]["build_id"] == GOLDEN_BUILD_ID
            assert record["published_at"] == GOLDEN_BUILD_TIME
