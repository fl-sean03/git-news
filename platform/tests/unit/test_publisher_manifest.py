"""Change classification -- the module that decides what the commit says.

Every one of the ten change types, plus ``removed``, plus the cases that must classify as
*nothing at all*. The last group matters most: a publisher that over-reports change is worse
than one that under-reports it, because a commit subject nobody trusts is a commit subject
nobody reads.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from gitnews.publisher.commit import symbol_counts
from gitnews.publisher.context import BuildContext
from gitnews.publisher.manifest import (
    CHANGE_TYPES,
    MANIFEST_BUCKETS,
    build_manifest,
    change_type_of,
    changed_event_ids,
    classify_event,
    empty_manifest,
    has_changes,
    importance_delta,
)
from gitnews.schemas import validate_or_raise

from .test_publisher_support import (
    BUILD_ID,
    BUILD_TIME,
    EVT_A,
    EVT_B,
    EVT_C,
    context,
    correction,
    event,
    repair_schema_registry,
)


@pytest.fixture(scope="module", autouse=True)
def _schema_registry() -> None:
    repair_schema_registry()


@pytest.fixture
def ctx() -> BuildContext:
    return context()


# --------------------------------------------------------------------------------------
# the ten change types, one test each
# --------------------------------------------------------------------------------------


def test_added_when_there_is_no_previous_record() -> None:
    assert classify_event(None, event()) == "added"


def test_modified_on_a_material_field() -> None:
    before = event()
    after = event(headline="Valdenia revises magnitude of Kestrel Basin event upward")
    assert classify_event(before, after) == "modified"


def test_confirmed_on_the_transition_into_confirmed() -> None:
    before = event(status="developing")
    after = event(status="confirmed")
    assert classify_event(before, after) == "confirmed"


def test_confirmed_does_not_fire_twice() -> None:
    """An already-confirmed event whose text moves is `modified`, not `confirmed` again.

    `confirmed` marks a threshold being crossed. Re-emitting it every build for an event that
    stayed confirmed would tell a consumer the verification bar was met again when nothing of
    the kind happened.
    """
    before = event(status="confirmed")
    after = event(status="confirmed", summary="A revised summary of the same development.")
    assert classify_event(before, after) == "modified"


def test_corrected_comes_from_the_correction_record_not_the_diff() -> None:
    before = event()
    after = event(summary="Corrected: the institute recorded a magnitude 6.4 event.")
    assert classify_event(before, after, corrected=False) == "modified"
    assert classify_event(before, after, corrected=True) == "corrected"


def test_superseded_when_superseded_by_is_newly_set() -> None:
    before = event()
    after = event(superseded_by=EVT_B)
    assert classify_event(before, after) == "superseded"


def test_merged_when_merged_from_gains_members() -> None:
    before = event()
    after = event(merged_from=[EVT_B])
    assert classify_event(before, after) == "merged"


def test_merged_does_not_fire_when_merged_from_shrinks() -> None:
    """Unwinding a bad merge is not a merge.

    Classifying it as `merged` would tell a consumer clusters were consolidated at the exact
    moment they were pulled apart.
    """
    before = event(merged_from=[EVT_B, EVT_C])
    after = event(merged_from=[EVT_B])
    assert classify_event(before, after) == "modified"


def test_split_when_split_into_gains_members() -> None:
    before = event()
    after = event(split_into=[EVT_B, EVT_C])
    assert classify_event(before, after) == "split"


def test_retracted_on_the_transition_into_retracted() -> None:
    before = event(status="confirmed")
    after = event(status="retracted")
    assert classify_event(before, after) == "retracted"


def test_rank_changed_when_only_importance_moves_at_the_threshold() -> None:
    before = event(importance=0.5)
    after = event(importance=0.52)
    assert classify_event(before, after) == "rank_changed"


def test_metadata_only_on_a_slug_rewrite() -> None:
    before = event(slug="valdenia-kestrel-basin-seismic")
    after = event(slug="valdenia-kestrel-basin-earthquake")
    assert classify_event(before, after) == "metadata_only"


def test_metadata_only_on_a_re_extracted_feature_vector() -> None:
    before = event(ranking_hints={"novelty": 0.8})
    after = event(ranking_hints={"novelty": 0.82})
    assert classify_event(before, after) == "metadata_only"


def test_removed_is_a_window_transition_not_a_change_type(ctx: BuildContext) -> None:
    manifest = build_manifest(
        {EVT_A: event(EVT_A)}, [], ctx, previous_window=[EVT_A]
    )
    assert manifest["removed"] == [EVT_A]
    assert all(manifest[bucket] == [] for bucket in CHANGE_TYPES)
    assert "removed" not in CHANGE_TYPES


# --------------------------------------------------------------------------------------
# the cases that must classify as nothing
# --------------------------------------------------------------------------------------


def test_identical_records_produce_no_change() -> None:
    assert classify_event(event(), event()) is None


def test_sub_threshold_importance_drift_is_not_published() -> None:
    """Below 0.01 the event is not rewritten at all (BUILD_PLAN 2.8)."""
    assert classify_event(event(importance=0.5), event(importance=0.505)) is None


def test_importance_drift_accumulates_against_the_published_value() -> None:
    """Three sub-threshold steps from one published baseline do cross the threshold.

    This is why the comparison baseline is the last *published* value rather than the last
    *computed* one: measuring against the latter would let an event slide arbitrarily far in
    0.009 steps while never once reporting a rank change.
    """
    published = event(importance=0.5)
    assert classify_event(published, event(importance=0.506)) is None
    assert classify_event(published, event(importance=0.512)) == "rank_changed"


def test_stamped_build_fields_are_not_a_change() -> None:
    """provenance, published_at and version move on every build that writes a file.

    Comparing them would classify every event as changed on every batch and reduce the diff
    to noise -- the exact failure ADR-0006 exists to prevent, applied to provenance.
    """
    before = event(
        version=3,
        published_at="2026-07-19T18:00:00Z",
        provenance={"build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2M7W"},
        last_change_type="added",
    )
    after = event(
        version=4,
        published_at=BUILD_TIME,
        provenance={"build_id": BUILD_ID},
        last_change_type="modified",
    )
    assert classify_event(before, after) is None


def test_float_noise_in_a_score_is_not_a_change() -> None:
    """0.9300000000000001 and 0.93 are the same published number."""
    assert classify_event(event(confidence=0.93), event(confidence=0.9300000000000001)) is None


# --------------------------------------------------------------------------------------
# the metadata_only / modified boundary, and the threshold arithmetic
# --------------------------------------------------------------------------------------


def test_metadata_only_contributes_to_no_commit_symbol(ctx: BuildContext) -> None:
    """The distinction that justifies the whole classifier (BUILD_PLAN 2.5)."""
    manifest = build_manifest(
        {EVT_A: event(EVT_A, slug="a")},
        [event(EVT_A, slug="b")],
        ctx,
        previous_window=[EVT_A],
    )
    assert manifest["metadata_only"] == [EVT_A]
    assert symbol_counts(manifest) == {"+": 0, "~": 0, "!": 0, "-": 0}
    # It still has to be published: bytes changed.
    assert has_changes(manifest) is True


def test_material_change_beats_metadata_change() -> None:
    before = event(slug="a", headline="Original headline for the Kestrel Basin event")
    after = event(slug="b", headline="Revised headline for the Kestrel Basin event")
    assert classify_event(before, after) == "modified"


def test_material_change_beats_rank_change() -> None:
    before = event(importance=0.5, headline="Original headline for the Kestrel event")
    after = event(importance=0.9, headline="Revised headline for the Kestrel event")
    assert classify_event(before, after) == "modified"


def test_rank_change_beats_metadata_change() -> None:
    before = event(importance=0.5, slug="a")
    after = event(importance=0.6, slug="b")
    assert classify_event(before, after) == "rank_changed"


@pytest.mark.parametrize(
    ("before_value", "after_value", "expected"),
    [
        (0.28, 0.29, "rank_changed"),  # float subtraction gives 0.009999999999999953
        (0.29, 0.28, "rank_changed"),  # and symmetric
        (0.07, 0.08, "rank_changed"),  # 0.009999999999999995
        (0.14, 0.15, "rank_changed"),  # 0.009999999999999981
        (0.5, 0.51, "rank_changed"),
        (0.6, 0.609, None),
        (0.29, 0.2989, None),
        (0.0, 0.01, "rank_changed"),
        (1.0, 0.99, "rank_changed"),
    ],
)
def test_rank_threshold_is_exact_decimal_arithmetic(
    before_value: float, after_value: float, expected: str | None
) -> None:
    """The IEEE-754 trap: ``0.29 - 0.28 == 0.009999999999999953`` as floats.

    A naive ``>= 0.01`` on that subtraction drops a rank change that arithmetically occurred.
    Three of the parameters above are values where float subtraction lands just below the
    threshold and exact decimal arithmetic lands exactly on it.
    """
    assert classify_event(event(importance=before_value), event(importance=after_value)) == expected


def test_importance_delta_is_exact_where_float_subtraction_is_not() -> None:
    assert 0.29 - 0.28 < 0.01  # the trap, stated as an executable fact
    assert importance_delta(event(importance=0.28), event(importance=0.29)) == Decimal("0.01")


# --------------------------------------------------------------------------------------
# precedence
# --------------------------------------------------------------------------------------


def test_retraction_outranks_a_correction_record() -> None:
    """A retraction usually arrives with a correction record of type `retraction`.

    Both project onto `!`, so the symbol is unaffected -- but the body counts and
    `last_change_type` are not, and "withdrawn" is what a reader needs to see.
    """
    before = event(status="confirmed")
    after = event(status="retracted")
    assert classify_event(before, after, corrected=True) == "retracted"


def test_correction_outranks_a_structural_change() -> None:
    before = event()
    after = event(merged_from=[EVT_B], split_into=[EVT_C], superseded_by=EVT_B)
    assert classify_event(before, after, corrected=True) == "corrected"


def test_split_outranks_merge_and_supersession() -> None:
    before = event()
    after = event(split_into=[EVT_B], merged_from=[EVT_C], superseded_by=EVT_B)
    assert classify_event(before, after) == "split"


def test_structural_change_outranks_a_status_confirmation() -> None:
    before = event(status="developing")
    after = event(status="confirmed", superseded_by=EVT_B)
    assert classify_event(before, after) == "superseded"


# --------------------------------------------------------------------------------------
# manifest assembly
# --------------------------------------------------------------------------------------


def test_every_event_lands_in_exactly_one_bucket(ctx: BuildContext) -> None:
    previous = {
        EVT_A: event(EVT_A, status="developing"),
        EVT_B: event(EVT_B, slug="before"),
        EVT_C: event(EVT_C),
    }
    current = [
        event(EVT_A, status="confirmed"),
        event(EVT_B, slug="after"),
    ]
    manifest = build_manifest(
        previous, current, ctx, previous_window=[EVT_A, EVT_B, EVT_C]
    )

    placements: dict[str, list[str]] = {}
    for bucket in MANIFEST_BUCKETS:
        for event_id in manifest[bucket]:
            placements.setdefault(event_id, []).append(bucket)

    assert placements == {EVT_A: ["confirmed"], EVT_B: ["metadata_only"], EVT_C: ["removed"]}


def test_manifest_carries_all_eleven_arrays_even_when_empty(ctx: BuildContext) -> None:
    manifest = empty_manifest(ctx)
    for bucket in MANIFEST_BUCKETS:
        assert manifest[bucket] == []
        assert manifest["counts"][bucket] == 0
    assert len(MANIFEST_BUCKETS) == 11  # noqa: PLR2004


def test_counts_always_equal_array_lengths(ctx: BuildContext) -> None:
    manifest = build_manifest(
        {EVT_B: event(EVT_B)},
        [event(EVT_A), event(EVT_B, status="confirmed")],
        ctx,
        previous_window=[EVT_B, EVT_C],
    )
    for bucket in MANIFEST_BUCKETS:
        assert manifest["counts"][bucket] == len(manifest[bucket])


def test_arrays_are_sorted_by_id_ascending(ctx: BuildContext) -> None:
    manifest = build_manifest({}, [event(EVT_C), event(EVT_A), event(EVT_B)], ctx)
    assert manifest["added"] == sorted([EVT_A, EVT_B, EVT_C])


def test_manifest_validates_against_the_public_schema(ctx: BuildContext) -> None:
    manifest = build_manifest(
        {EVT_A: event(EVT_A)},
        [event(EVT_A, status="confirmed"), event(EVT_B)],
        ctx,
        previous_window=[EVT_A, EVT_C],
        corrections=[correction(EVT_B)],
        base_commit="4f2c9a1e8b3d7c6a5f0e2d1b9c8a7f6e5d4c3b2a",
    )
    validate_or_raise(manifest, "update")


def test_manifest_commit_is_null_on_disk(ctx: BuildContext) -> None:
    """The manifest is one of the files being committed, so its own hash cannot exist yet."""
    assert empty_manifest(ctx)["commit"] is None


def test_base_commit_is_null_for_a_first_publication(ctx: BuildContext) -> None:
    assert empty_manifest(ctx)["base_commit"] is None


def test_changed_event_ids_excludes_removed(ctx: BuildContext) -> None:
    """A removed event's file must not be rewritten -- only latest.* stops listing it."""
    manifest = build_manifest(
        {EVT_C: event(EVT_C)}, [event(EVT_A)], ctx, previous_window=[EVT_C]
    )
    assert manifest["removed"] == [EVT_C]
    assert changed_event_ids(manifest) == [EVT_A]


def test_change_type_of_finds_the_bucket(ctx: BuildContext) -> None:
    manifest = build_manifest({}, [event(EVT_A)], ctx)
    assert change_type_of(manifest, EVT_A) == "added"
    assert change_type_of(manifest, EVT_B) is None


def test_an_event_that_left_the_window_earlier_is_not_removed_again(ctx: BuildContext) -> None:
    """`removed` is computed against the last published window, not against every event file.

    Collapsing the two inputs would report every event that ever left the feed as removed
    again on every subsequent build, forever.
    """
    manifest = build_manifest(
        {EVT_A: event(EVT_A), EVT_C: event(EVT_C)},
        [event(EVT_A)],
        ctx,
        previous_window=[EVT_A],  # EVT_C had already dropped out
    )
    assert manifest["removed"] == []


def test_a_correction_names_only_its_own_event(ctx: BuildContext) -> None:
    manifest = build_manifest(
        {EVT_A: event(EVT_A), EVT_B: event(EVT_B)},
        [
            event(EVT_A, summary="A corrected summary of the Kestrel Basin event."),
            event(EVT_B, summary="An ordinary revision of the Meridia trade event."),
        ],
        ctx,
        previous_window=[EVT_A, EVT_B],
        corrections=[correction(EVT_A)],
    )
    assert manifest["corrected"] == [EVT_A]
    assert manifest["modified"] == [EVT_B]


def test_has_changes_is_false_only_when_nothing_moved(ctx: BuildContext) -> None:
    assert has_changes(empty_manifest(ctx)) is False
    assert has_changes(build_manifest({}, [event(EVT_A)], ctx)) is True
    assert (
        has_changes(
            build_manifest(
                {EVT_A: event(EVT_A, slug="a")},
                [event(EVT_A, slug="b")],
                ctx,
                previous_window=[EVT_A],
            )
        )
        is True
    )
