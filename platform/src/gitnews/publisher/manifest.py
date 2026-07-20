"""Change classification and the update manifest.

This module decides what the commit says. An agent that pulls only the latest diff reads
``updates/YYYY/MM/DD/HHMM.jsonl`` and must be able to reconstruct exactly what moved in the
world (README line 46) -- so a misclassification here is not a cosmetic bug, it is the
product returning the wrong answer.

Classification compares **what was last published** against **what the store now holds**.
Not against what was last computed: an importance drift below the 0.01 threshold leaves the
event unwritten, so the next build measures its drift from the published value and the
sub-threshold movement accumulates rather than resetting. Measuring against the last
computed value instead would let an event slide arbitrarily far in 0.009 steps while never
once reporting a rank change.

Exactly one bucket per event. Overlaps are real -- a retraction usually arrives with a
correction record attached, and a merge changes the headline too -- so the precedence in
:data:`PRECEDENCE` is a decision, not a fallthrough, and it is ordered by what a reader most
needs to know. "This was withdrawn" outranks "this was corrected" outranks "this was
consolidated" outranks "the text changed".
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any, Final

from gitnews.core import RANK_CHANGE_THRESHOLD, score, sorted_records, stable_unique

from gitnews.publisher.context import BuildContext
from gitnews.publisher.render import normalize_event

__all__ = [
    "CHANGE_TYPES",
    "IGNORED_FIELDS",
    "MANIFEST_BUCKETS",
    "MATERIAL_FIELDS",
    "METADATA_FIELDS",
    "PRECEDENCE",
    "RANK_CHANGE_THRESHOLD",
    "build_manifest",
    "change_type_of",
    "changed_event_ids",
    "classify_event",
    "empty_manifest",
    "has_changes",
    "importance_delta",
    "manifest_rows",
]

#: The canonical ten-value change vocabulary (BUILD_PLAN 2.5). ``removed`` is deliberately
#: not a member: an event leaving the active window says nothing changed about the event,
#: only about the window.
CHANGE_TYPES: Final = (
    "added",
    "modified",
    "confirmed",
    "corrected",
    "superseded",
    "merged",
    "split",
    "retracted",
    "rank_changed",
    "metadata_only",
)

#: The eleven manifest arrays: the ten change types plus the window transition.
MANIFEST_BUCKETS: Final = (*CHANGE_TYPES, "removed")

#: The order classification is attempted in. First match wins.
PRECEDENCE: Final = (
    "retracted",
    "corrected",
    "split",
    "merged",
    "superseded",
    "confirmed",
    "modified",
    "rank_changed",
    "metadata_only",
)

#: ``rank_changed`` fires only when stored importance moves by at least this much
#: (BUILD_PLAN 2.8). Below it the event is not rewritten at all, which is what keeps
#: ranking churn out of the diff. Re-exported from :mod:`gitnews.core`: the ranker's
#: ``rank_changed`` predicate must use the identical number, and the publisher may not
#: import ranking, so the single definition lives in the leaf layer both share.

#: Fields whose movement *is* the news. Any change to one of these is material.
#:
#: ``importance`` is absent on purpose -- it is material only above
#: :data:`RANK_CHANGE_THRESHOLD`, and is handled by its own rule.
MATERIAL_FIELDS: Final = frozenset(
    {
        "claims",
        "confidence",
        "entities",
        "first_seen",
        "headline",
        "independent_source_count",
        "language",
        "locations",
        "merged_from",
        "resolution_note",
        "sources",
        "split_into",
        "status",
        "summary",
        "superseded_by",
        "supersedes",
        "topics",
    }
)

#: Fields a consumer would not act on. Changing one of these alone is ``metadata_only``,
#: which contributes to no commit symbol (BUILD_PLAN 2.5).
METADATA_FIELDS: Final = frozenset({"ranking_hints", "slug"})

#: Fields excluded from comparison entirely, for two distinct reasons.
#:
#: *Stamped by this build* -- ``$schema``, ``schema_version``, ``data_status``,
#: ``provenance``, ``published_at``. These change on every build that writes a file, so
#: comparing them would classify every event as changed on every batch and reduce the diff
#: to noise, which is the exact failure ADR-0006 exists to prevent.
#:
#: *Consequences of a change rather than evidence of one* -- ``version``, ``last_updated``,
#: ``last_change_type``. A version bump does not make an event newsworthy; it records that
#: something else did. Treating them as material would let a store that bumped a version
#: without changing anything fabricate a modification, and would make ``last_change_type``
#: -- which is written *from* the classification -- an input to it.
IGNORED_FIELDS: Final = frozenset(
    {
        "$schema",
        "data_status",
        "last_change_type",
        "last_updated",
        "provenance",
        "published_at",
        "schema_version",
        "version",
    }
)


def importance_delta(previous: Mapping[str, Any], current: Mapping[str, Any]) -> Decimal:
    """Absolute movement in stored importance, in exact decimal arithmetic.

    Float subtraction cannot be trusted against a 0.01 threshold: ``0.6 - 0.59`` evaluates
    to ``0.009999999999999898`` in IEEE-754, so a naive ``>= 0.01`` test would drop a rank
    change that arithmetically occurred. Both sides are quantized first, so the comparison
    is between the numbers that were or will be *published*, not between internal precision.
    """
    return abs(
        Decimal(str(score(current.get("importance", 0.0))))
        - Decimal(str(score(previous.get("importance", 0.0))))
    )


def _differs(previous: Mapping[str, Any], current: Mapping[str, Any], fields: Iterable[str]) -> bool:
    """True when any named field differs, treating absence and ``None`` as distinct values.

    ``.get(f)`` rather than membership testing: an optional field that appears, disappears,
    or flips to null has changed, and a comparison that only looked at keys present in both
    would miss precisely the supersession and retraction transitions this ledger exists to
    record.
    """
    for name in fields:
        if _normalized(previous.get(name)) != _normalized(current.get(name)):
            return True
    return False


def _normalized(value: Any) -> Any:
    """Fold a value to its published form before comparison.

    Scores are compared quantized, so internal float noise -- ``0.9300000000000001`` against
    ``0.93`` -- cannot masquerade as a material change. Lists and mappings are folded
    recursively; array *order* is deliberately still significant, because the publisher
    imposes a declared total order on every array before writing, so two orderings of the
    same members can only reach here from an upstream that violated it.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return score(value)
    if isinstance(value, Mapping):
        return {k: _normalized(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_normalized(v) for v in value]
    return value


def _gained_members(previous: Mapping[str, Any], current: Mapping[str, Any], field: str) -> bool:
    """True when an array field acquired members it did not have before.

    Gained, not merely changed: ``merged_from`` losing an entry is a correction to a bad
    merge, not a merge, and classifying it as ``merged`` would tell a consumer that clusters
    were consolidated at the moment they were pulled apart.
    """
    before = set(previous.get(field) or ())
    after = set(current.get(field) or ())
    return bool(after - before)


def classify_event(
    previous: Mapping[str, Any] | None,
    current: Mapping[str, Any],
    *,
    corrected: bool = False,
) -> str | None:
    """The single change type for one event, or ``None`` when nothing publishable changed.

    ``corrected`` is an input rather than something inferred from the record, because a
    correction is defined by the existence of an evidenced correction record (README line
    883), not by a field having moved. Two events can show byte-identical headline changes
    where one is a correction and the other is a development, and only the correction record
    distinguishes them.

    The ``metadata_only`` boundary is the subtle one and the reason this function exists as a
    unit rather than inline in :func:`build_manifest`. A slug rewrite, a re-extracted feature
    vector, or an importance nudge of 0.004 must all reach ``metadata_only`` or ``None`` --
    never ``modified`` -- because ``modified`` projects onto the ``~`` symbol in the commit
    subject, and a subject that claims material change where there is none trains every
    consumer to stop reading it.

    Both sides are normalized before comparison. ``previous`` was read back from a rendered
    file, whose arrays the publisher sorted on the way out; ``current`` comes straight from
    the store, where it may sit in any order. Comparing them unnormalized would report an
    event as ``modified`` on every build for the rest of its life purely because the store
    holds its ``entities[]`` in insertion order.
    """
    if previous is None:
        return "added"

    previous = normalize_event(previous)
    current = normalize_event(current)

    if current.get("status") == "retracted" and previous.get("status") != "retracted":
        return "retracted"

    if corrected:
        return "corrected"

    if _gained_members(previous, current, "split_into"):
        return "split"

    if _gained_members(previous, current, "merged_from"):
        return "merged"

    if previous.get("superseded_by") is None and current.get("superseded_by") is not None:
        return "superseded"

    if current.get("status") == "confirmed" and previous.get("status") != "confirmed":
        return "confirmed"

    if _differs(previous, current, MATERIAL_FIELDS):
        return "modified"

    if importance_delta(previous, current) >= RANK_CHANGE_THRESHOLD:
        return "rank_changed"

    if _differs(previous, current, METADATA_FIELDS):
        return "metadata_only"

    # Sub-threshold importance drift with nothing else moving lands here: not written, not
    # reported. The published value stays as the baseline the next build measures against.
    return None


def empty_manifest(ctx: BuildContext, *, base_commit: str | None = None) -> dict[str, Any]:
    """A manifest with every array present and empty.

    All eleven arrays are emitted even when empty. An omitted empty array would make the
    manifest's shape depend on its content, so a change type occurring for the first time
    would appear in the diff as an inserted line rather than a populated one, and a consumer
    indexing by key would have to distinguish "nothing happened" from "this field does not
    exist".
    """
    record: dict[str, Any] = {
        "base_commit": base_commit,
        "build_id": ctx.build_id,
        # Null on disk, and not an error: the manifest is one of the files being committed,
        # so its own commit hash cannot exist when it is written -- writing it would change
        # the tree and therefore the hash. Consumers reading it out of Git already know the
        # commit from Git.
        "commit": None,
        "counts": {bucket: 0 for bucket in sorted(MANIFEST_BUCKETS)},
        "data_status": ctx.data_status,
        "id": ctx.update_id,
        "published_at": ctx.build_time,
        "schema_version": ctx.schema_version,
    }
    for bucket in MANIFEST_BUCKETS:
        record[bucket] = []
    return record


def build_manifest(
    previous_events: Mapping[str, Mapping[str, Any]],
    current_events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    *,
    previous_window: Iterable[str] = (),
    corrections: Iterable[Mapping[str, Any]] = (),
    base_commit: str | None = None,
) -> dict[str, Any]:
    """Diff previous published state against the current active window.

    ``previous_events`` is every event file already in the repository, keyed by id;
    ``current_events`` is the active window this build would publish;
    ``previous_window`` is the id list from the repository's ``latest.json``.

    The two previous inputs are separate because they answer different questions. An event
    file's presence says the event was *ever* published, which is what distinguishes ``added``
    from a re-entry. Membership of the last window says it was *listed*, which is what
    ``removed`` is about. Collapsing them would report every event that ever left the feed as
    removed again on every subsequent build.
    """
    manifest = empty_manifest(ctx, base_commit=base_commit)

    corrected_ids = stable_unique([str(c["event_id"]) for c in corrections])
    current_by_id = {str(e["id"]): e for e in current_events}

    buckets: dict[str, list[str]] = {bucket: [] for bucket in MANIFEST_BUCKETS}

    for event_id, event in current_by_id.items():
        change = classify_event(
            previous_events.get(event_id),
            event,
            corrected=event_id in corrected_ids,
        )
        if change is not None:
            buckets[change].append(event_id)

    # `removed` is a window transition, not a change type: the event file and its history are
    # untouched, only latest.* stops listing it.
    for event_id in stable_unique(list(previous_window)):
        if event_id not in current_by_id:
            buckets["removed"].append(event_id)

    for bucket, ids in buckets.items():
        ordered = sorted_records(stable_unique(ids), key=str)
        manifest[bucket] = ordered
        manifest["counts"][bucket] = len(ordered)

    return manifest


def has_changes(manifest: Mapping[str, Any]) -> bool:
    """True when any of the eleven arrays is non-empty.

    Note the width: ``metadata_only`` counts. It contributes to no commit *symbol*, but it
    does change published bytes, and a build that rewrote files without committing them would
    leave the working tree disagreeing with HEAD -- so the "publish nothing" decision is made
    on all eleven buckets while the subject line is projected from four.
    """
    return any(manifest.get(bucket) for bucket in MANIFEST_BUCKETS)


def changed_event_ids(manifest: Mapping[str, Any]) -> list[str]:
    """Every event whose file this build must rewrite, sorted.

    ``removed`` is excluded. An event leaving the active window is not a statement about the
    event, so its file must not be touched -- rewriting it would put a delete-plus-add in the
    diff for a story nobody changed.
    """
    ids: list[str] = []
    for bucket in CHANGE_TYPES:
        ids.extend(str(i) for i in manifest.get(bucket, ()))
    return sorted_records(stable_unique(ids), key=str)


def change_type_of(manifest: Mapping[str, Any], event_id: str) -> str | None:
    """Which bucket an event landed in, for stamping ``last_change_type`` on its file."""
    for bucket in CHANGE_TYPES:
        if event_id in manifest.get(bucket, ()):
            return bucket
    return None


def manifest_rows(manifest: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    """The manifest as JSONL rows. One batch is one line."""
    return [manifest]
