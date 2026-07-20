"""Commit-message formatting -- the product's smallest interface.

``git log --oneline`` on this repository is supposed to be a readable history of the world.
That holds only if the subject is exact: the right stamp, the right symbols, no symbol for a
count of zero, and no commit at all when nothing happened.
"""

from __future__ import annotations

from typing import Any

import pytest

from gitnews.publisher.commit import (
    SYMBOL_ORDER,
    SYMBOLS,
    body_counts,
    commit_body,
    commit_message,
    commit_subject,
    should_commit,
    symbol_counts,
)
from gitnews.publisher.context import BuildContext
from gitnews.publisher.manifest import CHANGE_TYPES, MANIFEST_BUCKETS, empty_manifest

from .test_publisher_support import BUILD_ID, context

EVENT_IDS = [
    f"evt_01K0A2Z6RMTH7N4J9W8G5A2{a}{b}"
    for a in "MNPQ"
    for b in "123456789ABCDEFGHJKMNPQRSTV"
]


@pytest.fixture
def ctx() -> BuildContext:
    return context(build_time="2026-07-19T18:40:00Z")


def manifest_with(ctx: BuildContext, **counts: int) -> dict[str, Any]:
    """A manifest populated with the requested number of distinct ids per bucket."""
    record = empty_manifest(ctx)
    cursor = 0
    for bucket, count in counts.items():
        ids = EVENT_IDS[cursor : cursor + count]
        cursor += count
        record[bucket] = sorted(ids)
        record["counts"][bucket] = count
    return record


# --------------------------------------------------------------------------------------
# the subject
# --------------------------------------------------------------------------------------


def test_the_readme_subject_reproduces_exactly(ctx: BuildContext) -> None:
    """``news: 2026-07-19T18:40Z +14 ~9 !2 -1`` (README line 372).

    ``!2`` is one corrected plus one retracted: the two share a symbol because a consumer that
    acted on a wrong value needs to notice either one.
    """
    manifest = manifest_with(ctx, added=14, modified=9, corrected=1, retracted=1, removed=1)
    assert commit_subject(manifest, ctx) == "news: 2026-07-19T18:40Z +14 ~9 !2 -1"


def test_subject_uses_minute_precision_and_truncates(ctx: BuildContext) -> None:
    """Seconds are noise at a five-minute cadence, and truncation never overstates the time."""
    late = context(build_time="2026-07-19T18:40:59Z")
    manifest = manifest_with(late, added=1)
    assert commit_subject(manifest, late) == "news: 2026-07-19T18:40Z +1"


def test_subject_stamp_matches_the_manifest_path(ctx: BuildContext) -> None:
    """One glance connects a commit to the manifest that explains it."""
    assert ctx.minute_stamp.replace("-", "").replace(":", "")[-5:-1] in ctx.update_path
    assert ctx.update_path == "updates/2026/07/19/1840.jsonl"


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ({"added": 3}, "news: 2026-07-19T18:40Z +3"),
        ({"modified": 2}, "news: 2026-07-19T18:40Z ~2"),
        ({"corrected": 1}, "news: 2026-07-19T18:40Z !1"),
        ({"removed": 4}, "news: 2026-07-19T18:40Z -4"),
        ({"added": 1, "removed": 1}, "news: 2026-07-19T18:40Z +1 -1"),
        ({"added": 2, "retracted": 1}, "news: 2026-07-19T18:40Z +2 !1"),
        ({"confirmed": 5}, "news: 2026-07-19T18:40Z ~5"),
        ({"rank_changed": 7}, "news: 2026-07-19T18:40Z ~7"),
    ],
)
def test_a_zero_count_omits_its_symbol_entirely(
    ctx: BuildContext, counts: dict[str, int], expected: str
) -> None:
    """Never ``+14 ~9 !0 -0``. The subject is scanned, not parsed."""
    assert commit_subject(manifest_with(ctx, **counts), ctx) == expected


def test_symbols_appear_in_readme_order(ctx: BuildContext) -> None:
    manifest = manifest_with(ctx, added=1, modified=1, corrected=1, removed=1)
    # Split rather than index: `-` also occurs inside the date, and a naive search would
    # find the hyphen in `2026-07-19` first.
    tokens = commit_subject(manifest, ctx).split(" ")[2:]
    assert [token[0] for token in tokens] == list(SYMBOL_ORDER)


def test_the_tilde_group_is_summed_not_listed(ctx: BuildContext) -> None:
    """Six change types collapse onto one symbol; the subject shows the total."""
    manifest = manifest_with(
        ctx, modified=1, confirmed=2, superseded=3, merged=4, split=5, rank_changed=6
    )
    assert commit_subject(manifest, ctx) == "news: 2026-07-19T18:40Z ~21"


def test_metadata_only_contributes_to_no_symbol(ctx: BuildContext) -> None:
    """BUILD_PLAN 2.5: putting it in the subject would imply material change where there is none."""
    manifest = manifest_with(ctx, metadata_only=9)
    assert symbol_counts(manifest) == {"+": 0, "~": 0, "!": 0, "-": 0}
    assert commit_subject(manifest, ctx) == "news: 2026-07-19T18:40Z"


def test_every_change_type_is_projected_exactly_once() -> None:
    """No change type may belong to two symbols, and only metadata_only may belong to none."""
    projected = [t for buckets in SYMBOLS.values() for t in buckets]
    assert len(projected) == len(set(projected))
    unprojected = set(CHANGE_TYPES) - set(projected)
    assert unprojected == {"metadata_only"}
    assert set(projected) | unprojected | {"removed"} == set(MANIFEST_BUCKETS)


def test_removed_is_projected_but_is_not_a_change_type() -> None:
    assert SYMBOLS["-"] == ("removed",)
    assert "removed" not in CHANGE_TYPES


# --------------------------------------------------------------------------------------
# the body
# --------------------------------------------------------------------------------------


def test_body_carries_the_six_guide_fields(ctx: BuildContext) -> None:
    manifest = manifest_with(ctx, added=14, modified=9, corrected=1, retracted=1, removed=1)
    assert commit_body(manifest, ctx).splitlines() == [
        f"build: {BUILD_ID}",
        "schema: 0.1.0",
        "events-added: 14",
        "events-modified: 9",
        "events-corrected: 1",
        "events-retracted: 1",
    ]


def test_body_prints_zero_counts(ctx: BuildContext) -> None:
    """Unlike the subject. The body is parsed more often than it is read, and a field that
    vanishes at zero forces every parser to distinguish 'none' from 'not reported'."""
    body = commit_body(manifest_with(ctx, added=1), ctx)
    assert "events-modified: 0" in body
    assert "events-corrected: 0" in body
    assert "events-retracted: 0" in body


def test_body_modified_is_the_whole_tilde_group(ctx: BuildContext) -> None:
    """It is the body's expansion of the subject symbol, matching the README webhook payload."""
    manifest = manifest_with(ctx, modified=2, confirmed=3, merged=1)
    assert body_counts(manifest)["events-modified"] == 6
    assert "~6" in commit_subject(manifest, ctx)


def test_bang_symbol_equals_corrected_plus_retracted(ctx: BuildContext) -> None:
    manifest = manifest_with(ctx, corrected=3, retracted=4)
    counts = body_counts(manifest)
    assert symbol_counts(manifest)["!"] == counts["events-corrected"] + counts["events-retracted"]


def test_message_is_subject_blank_line_body_newline(ctx: BuildContext) -> None:
    manifest = manifest_with(ctx, added=1)
    message = commit_message(manifest, ctx)
    assert message.startswith("news: 2026-07-19T18:40Z +1\n\n")
    assert message.endswith("events-retracted: 0\n")
    assert message.splitlines()[1] == ""


# --------------------------------------------------------------------------------------
# the no-changes rule
# --------------------------------------------------------------------------------------


def test_an_empty_manifest_must_not_commit(ctx: BuildContext) -> None:
    """Empty commits would make the history a record of how often the publisher ran."""
    assert should_commit(empty_manifest(ctx)) is False


def test_formatting_a_message_for_an_empty_manifest_raises(ctx: BuildContext) -> None:
    """The refusal lives here too, so a caller that skipped should_commit() still cannot
    produce a message for a batch that must not be committed."""
    with pytest.raises(ValueError, match="no changes"):
        commit_message(empty_manifest(ctx), ctx)


@pytest.mark.parametrize("bucket", MANIFEST_BUCKETS)
def test_any_single_populated_bucket_permits_a_commit(ctx: BuildContext, bucket: str) -> None:
    """Including metadata_only, whose symbol count is zero: bytes changed, so it publishes."""
    assert should_commit(manifest_with(ctx, **{bucket: 1})) is True


def test_metadata_only_commits_under_a_subjectless_subject(ctx: BuildContext) -> None:
    """The honest rendering: something was published, and none of it was material."""
    manifest = manifest_with(ctx, metadata_only=2)
    assert should_commit(manifest) is True
    assert commit_message(manifest, ctx).splitlines()[0] == "news: 2026-07-19T18:40Z"


# --------------------------------------------------------------------------------------
# determinism
# --------------------------------------------------------------------------------------


def test_the_message_is_a_pure_function_of_manifest_and_context(ctx: BuildContext) -> None:
    manifest = manifest_with(ctx, added=2, confirmed=1, corrected=1, removed=3)
    assert commit_message(manifest, ctx) == commit_message(manifest, ctx)


def test_bucket_order_in_the_manifest_dict_does_not_change_the_message(ctx: BuildContext) -> None:
    """A dict rebuilt in a different key order must serialize to the same commit."""
    manifest = manifest_with(ctx, added=2, corrected=1, removed=1)
    shuffled = {key: manifest[key] for key in reversed(list(manifest))}
    assert commit_message(shuffled, ctx) == commit_message(manifest, ctx)
