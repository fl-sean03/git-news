"""Reading a published ledger: ``gitnews.cli.repo``.

The reader is the load-bearing half of the §35.8 proof, so these tests are about what it can
and cannot see. Ordering assertions are as important as content ones -- a consumer that gets
the right changes in an unstable order cannot diff two runs of the same command.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gitnews.cli.repo import (
    MANIFEST_BUCKETS,
    NotFound,
    Repository,
    RepositoryError,
    parse_commit_range,
    parse_duration,
    summarize,
    symbol_counts,
)

from .test_cli_support import (
    EVT_GRID,
    EVT_QUAKE,
    EVT_TRADE,
    UPD_ONE,
    UPD_TWO,
    bare_ledger,  # noqa: F401 -- imported so pytest sees the fixture
    ledger,  # noqa: F401
)


# -- durations and ranges ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "hours"),
    [("30m", 0.5), ("2h", 2.0), ("24h", 24.0), ("7d", 168.0), ("1w", 168.0)],
)
def test_parse_duration_accepts_the_documented_units(text: str, hours: float) -> None:
    assert parse_duration(text) == pytest.approx(hours)


@pytest.mark.parametrize("text", ["", "2 hours", "2", "h", "-2h", "2y", "2.5h", "30s"])
def test_parse_duration_rejects_everything_else(text: str) -> None:
    """Including ``30s``: the publication cadence is five minutes, so a sub-minute window
    is a question the ledger cannot answer differently from a one-minute one."""
    with pytest.raises(RepositoryError):
        parse_duration(text)


def test_parse_commit_range_splits_on_two_dots() -> None:
    assert parse_commit_range("HEAD~3..HEAD") == ("HEAD~3", "HEAD")


@pytest.mark.parametrize("text", ["HEAD", "..HEAD", "--upload-pack=x..HEAD", "a..-b"])
def test_parse_commit_range_rejects_option_shaped_revisions(text: str) -> None:
    """A revision beginning with ``-`` would reach git's argv as an option.

    Not exploitable through a shell -- nothing here uses one -- but a flag smuggled into a
    revision slot is still a way to make the tool do something its caller did not ask for
    (BUILD_PLAN 2.11).
    """
    with pytest.raises(RepositoryError):
        parse_commit_range(text)


# -- opening -----------------------------------------------------------------------------


def test_opening_a_missing_directory_fails(tmp_path: Path) -> None:
    with pytest.raises(RepositoryError):
        Repository(tmp_path / "nowhere")


def test_a_directory_that_is_not_a_ledger_says_so(tmp_path: Path) -> None:
    repo = Repository(tmp_path)
    with pytest.raises(NotFound, match="latest.json"):
        repo.latest()


# -- the feed ----------------------------------------------------------------------------


def test_summaries_are_returned_in_published_order(ledger: Path) -> None:
    """Not re-sorted. ``latest.json`` is already in the pinned feed order, and re-deriving it
    would need a build time -- the wall-clock dependency the CLI refuses to have."""
    repo = Repository(ledger)
    written = [e["id"] for e in json.loads((ledger / "latest.json").read_text())["events"]]
    assert [s["id"] for s in repo.summaries()] == written


def test_anchor_is_the_feeds_own_last_publication(ledger: Path) -> None:
    assert Repository(ledger).anchor() == "2026-07-19T18:40:00Z"


def test_data_status_is_discoverable_before_any_record_is_fetched(ledger: Path) -> None:
    assert Repository(ledger).data_status() == "fixture"


def test_data_status_is_unknown_rather_than_assumed_live(tmp_path: Path) -> None:
    """A ledger that declares nothing must not be reported as real data by default."""
    assert Repository(tmp_path).data_status() == "unknown"


# -- events ------------------------------------------------------------------------------


def test_event_file_resolves_through_the_feed(ledger: Path) -> None:
    assert (
        Repository(ledger).event_file(EVT_QUAKE)
        == "events/2026/07/19/14/evt_01K0A2Z6RMTH7N4J9W8G5A2T01.json"
    )


def test_event_file_falls_back_to_a_filesystem_walk(ledger: Path, tmp_path: Path) -> None:
    """An event that has left the active window still has a file, and must still be readable.

    This is the case ``removed`` creates on every real ledger: the feed stops listing the
    event, the record stays. A reader that only consulted ``latest.json`` would report the
    ledger's own history as missing.
    """
    clone = tmp_path / "windowless"
    clone.mkdir()
    (clone / "events").mkdir()
    source = ledger / "events/2026/07/19/14"
    target = clone / "events/2026/07/19/14"
    target.mkdir(parents=True)
    (target / f"{EVT_QUAKE}.json").write_text((source / f"{EVT_QUAKE}.json").read_text())

    assert Repository(clone).event(EVT_QUAKE)["id"] == EVT_QUAKE


def test_an_unknown_event_is_not_found(ledger: Path) -> None:
    with pytest.raises(NotFound):
        Repository(ledger).event("evt_01K0A2Z6RMTH7N4J9W8G5A2ZZZ")


@pytest.mark.parametrize(
    "hostile",
    [
        "../../../etc/passwd",
        "evt_../../../etc/passwd",
        "evt_01K0A2Z6RMTH7N4J9W8G5A2T01/../../../../etc/passwd",
        "",
    ],
)
def test_event_ids_are_validated_before_they_reach_the_filesystem(
    ledger: Path, hostile: str
) -> None:
    """The id is interpolated into a glob and joined onto a path.

    ``ID_RE`` admits only ``evt_`` plus 26 Crockford base32 characters, which cannot contain a
    separator, so validation is what stands between a user-supplied string and a traversal.
    """
    with pytest.raises(ValueError):
        Repository(ledger).event_file(hostile)


def test_event_paths_are_sorted(ledger: Path) -> None:
    paths = Repository(ledger).event_paths()
    assert paths == sorted(paths)
    assert len(paths) == 3


# -- updates -----------------------------------------------------------------------------


def test_updates_are_ordered_by_publication_time(ledger: Path) -> None:
    updates = Repository(ledger).updates()
    assert [u.id for u in updates] == [UPD_ONE, UPD_TWO]


def test_latest_update_is_the_most_recent_batch(ledger: Path) -> None:
    """The default ``diff`` reports this and only this -- guide §35.8's "inspect only the
    latest diff"."""
    assert Repository(ledger).latest_update().id == UPD_TWO


def test_changes_transpose_the_manifest_into_one_row_per_event(ledger: Path) -> None:
    changes = Repository(ledger).latest_update().changes()
    assert [(c.event_id, c.change_type) for c in changes] == [
        (EVT_GRID, "added"),
        (EVT_TRADE, "confirmed"),
    ]


def test_changes_come_back_in_declared_bucket_order(ledger: Path) -> None:
    """``added`` before ``confirmed`` is the update schema's own order, and the order of
    decreasing consequence -- not alphabetical, which would put ``added`` after nothing."""
    changes = Repository(ledger).latest_update().changes()
    positions = [MANIFEST_BUCKETS.index(c.change_type) for c in changes]
    assert positions == sorted(positions)


def test_updates_between_is_half_open_at_the_bottom(ledger: Path) -> None:
    """So that ``--since`` run twice across a boundary does not re-report the same batch."""
    repo = Repository(ledger)
    exactly_on = repo.updates_between("2026-07-19T15:10:00Z", "2026-07-19T18:40:00Z")
    assert [u.id for u in exactly_on] == [UPD_TWO]

    just_before = repo.updates_between("2026-07-19T15:09:59Z", "2026-07-19T18:40:00Z")
    assert [u.id for u in just_before] == [UPD_ONE, UPD_TWO]


def test_updates_since_counts_back_from_the_anchor(ledger: Path) -> None:
    """The anchor is the feed's last publication, and the batch published *at* it counts.

    ``--since 1h`` on a feed whose newest batch is the anchor must show that batch: the
    window is closed at the top, so asking for the last hour cannot exclude the thing that
    defines it.
    """
    repo = Repository(ledger)
    assert [u.id for u in repo.updates_since(1.0)] == [UPD_TWO]
    assert [u.id for u in repo.updates_since(24.0)] == [UPD_ONE, UPD_TWO]
    # An explicit anchor moves the whole window, rather than only its lower edge.
    assert [u.id for u in repo.updates_since(1.0, anchor="2026-07-19T16:00:00Z")] == [UPD_ONE]
    assert [u.id for u in repo.updates_since(0.5, anchor="2026-07-19T16:00:00Z")] == []


def test_symbol_counts_project_the_pinned_table(ledger: Path) -> None:
    """BUILD_PLAN 2.5: ``confirmed`` is a ``~``, not a symbol of its own."""
    counts = symbol_counts(Repository(ledger).latest_update().changes())
    assert counts == {"+": 1, "~": 1, "!": 0, "-": 0}


def test_metadata_only_projects_onto_no_symbol(ledger: Path) -> None:
    """A subject claiming material change where a slug moved trains readers to stop reading
    it (BUILD_PLAN 2.5)."""
    from gitnews.cli.repo import Change

    change = Change(EVT_QUAKE, "metadata_only", UPD_ONE, "2026-07-19T15:10:00Z")
    assert change.symbol == ""
    assert symbol_counts([change]) == {"+": 0, "~": 0, "!": 0, "-": 0}


# -- corrections, registry ----------------------------------------------------------------


def test_corrections_are_ordered_by_publication_then_id(ledger: Path) -> None:
    rows = Repository(ledger).corrections()
    assert [r["id"] for r in rows] == ["cor_01K0A2Z6RMTH7N4J9W8G5A2X01"]
    assert rows == sorted(rows, key=lambda r: (r["published_at"], r["id"]))


def test_a_ledger_without_corrections_returns_an_empty_list(tmp_path: Path) -> None:
    assert Repository(tmp_path).corrections() == []


def test_registry_is_read_whole(ledger: Path) -> None:
    registry = Repository(ledger).registry()
    assert len(registry["publishers"]) == 2
    assert registry["data_status"] == "fixture"


# -- git ----------------------------------------------------------------------------------


def test_history_is_oldest_first(ledger: Path) -> None:
    """A version history read top to bottom should follow the story the way it happened."""
    entries = Repository(ledger).history(EVT_TRADE)
    assert [e.version for e in entries] == [1, 3]
    assert [e.status for e in entries] == ["developing", "confirmed"]


def test_history_carries_the_state_at_each_commit_not_just_the_commit(ledger: Path) -> None:
    """The commit says when; the state says what the record claimed at that point, which is
    what a reader auditing a change actually needs."""
    first, second = Repository(ledger).history(EVT_TRADE)
    assert first.last_change_type == "added"
    assert second.last_change_type == "confirmed"
    assert first.subject.startswith("news: ")


def test_history_needs_a_git_repository(bare_ledger: Path) -> None:
    with pytest.raises(RepositoryError, match="not a git repository"):
        Repository(bare_ledger).history(EVT_TRADE)


def test_commit_ranges_resolve_manifests_touched_in_that_range(ledger: Path) -> None:
    updates = Repository(ledger).updates_in_range("HEAD~1", "HEAD")
    assert [u.id for u in updates] == [UPD_TWO]


def test_everything_except_history_works_without_git(bare_ledger: Path) -> None:
    """A consumer who downloaded a tarball rather than cloning still gets the feed."""
    repo = Repository(bare_ledger)
    assert repo.is_git is False
    assert len(repo.summaries()) == 3
    assert repo.latest_update().id == UPD_TWO
    assert repo.event(EVT_QUAKE)["id"] == EVT_QUAKE


# -- projections ---------------------------------------------------------------------------


def test_summarize_projects_the_fields_the_cli_displays(ledger: Path) -> None:
    repo = Repository(ledger)
    path = repo.event_file(EVT_QUAKE)
    summary = summarize(repo.event(EVT_QUAKE), path)
    assert summary["id"] == EVT_QUAKE
    assert summary["path"] == path
    assert summary["status"] == "retracted"
    assert "claims" not in summary
    assert "sources" not in summary


def test_artifacts_are_listed_in_path_order_with_their_schemas(ledger: Path) -> None:
    artifacts = Repository(ledger).artifacts()
    assert [a.path for a in artifacts] == sorted(a.path for a in artifacts)
    by_path = {a.path: a.schema for a in artifacts}
    assert by_path["latest.json"] == "latest"
    assert by_path["sources/registry.json"] == "source-registry"
    assert by_path["updates/2026/07/19/1840.jsonl"] == "update"
    assert by_path["corrections/2026-07.jsonl"] == "correction"
    # latest.jsonl carries EventSummary objects, which have no standalone schema file; the
    # feed-agreement check covers them instead.
    assert by_path["latest.jsonl"] is None
    assert by_path["latest.md"] is None


def test_reading_malformed_json_names_the_file_and_the_line(tmp_path: Path) -> None:
    (tmp_path / "latest.jsonl").write_text('{"ok": 1}\nnot json\n')
    with pytest.raises(RepositoryError, match="latest.jsonl:2"):
        Repository(tmp_path).read_jsonl("latest.jsonl")
