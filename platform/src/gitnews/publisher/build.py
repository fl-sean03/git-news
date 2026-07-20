"""``publish()`` -- the whole loop, from store to commit.

This is the function the Phase 1 exit gate is stated about: *given a fixed fixture database,
repeated builds produce byte-identical repository output, and a Git diff correctly reflects
added, modified, corrected, and retracted events* (BUILD_PLAN 1.3).

The order of operations is the load-bearing part.

**Classify before rendering.** The manifest is computed from the store against previously
published state, and only the events it names are re-rendered. Rendering everything and
letting Git decide what changed would look equivalent and is not: ``published_at`` and
``provenance.build_id`` are stamped per build, so a full re-render rewrites every event file
on every batch, every event appears in every diff, and the diff -- the entire product --
stops carrying information (ADR-0006's argument applied to provenance).

**Decide "commit at all" before touching anything.** Views like ``latest.json`` and
``rankings/*.json`` carry ``generated_at`` and ``build_id``, so their bytes change on every
build whether or not the world did. If file-level diffing decided whether to commit, the
publisher would emit an empty-signal commit every five minutes forever. The manifest decides;
the files follow.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from gitnews.core import canonical_jsonl, stable_unique

from gitnews.publisher import render
from gitnews.publisher.commit import commit_message, should_commit
from gitnews.publisher.context import BuildContext
from gitnews.publisher.gitio import (
    Artifact,
    PublicationAborted,
    TransactionResult,
    commit_env,
    head_commit,
    read_published_events,
    read_published_window,
    transact,
)
from gitnews.publisher.manifest import (
    build_manifest,
    change_type_of,
    changed_event_ids,
)
from gitnews.publisher.render import ACTIVE_WINDOW, ActiveWindow, RankingPlan

__all__ = [
    "PublicationAborted",
    "PublicationResult",
    "PublicationSource",
    "StaticSource",
    "plan_artifacts",
    "publish",
]


@runtime_checkable
class PublicationSource(Protocol):
    """The three collections the publisher reads.

    A structural protocol rather than a concrete class so the publisher depends on the shape
    of the data and not on the store implementation -- a JSON-backed fixture store and a
    Postgres-backed one are the same object here, which is the property that makes the
    Phase 1 loop testable without a database (BUILD_PLAN 1.1).
    """

    def events(self) -> Sequence[Mapping[str, Any]]:
        """Every event the store holds. Window selection is the publisher's job."""

    def corrections(self) -> Sequence[Mapping[str, Any]]:
        """Every correction record the store holds, across all months."""

    def publishers(self) -> Sequence[Mapping[str, Any]]:
        """Registry publisher entities."""

    # An optional fourth method, deliberately not declared here: ``source_documents()``,
    # returning the store's full ``SourceDocument`` records. It is read by duck-typing in
    # :func:`_source_policies` rather than being part of the protocol, because a caller
    # holding only events is a legitimate publisher client and adding a required method
    # would break it. What it buys when present is the *per-document* quotation limit --
    # ``quotation_limit`` and ``redistribution`` live on the full record and are
    # deliberately not projected onto the ``EmbeddedSource`` an event publishes, so they
    # cannot be recovered from the artifacts alone. Absent it, the schema ceiling still
    # applies; the gate is never looser, only less specific.


@dataclass(frozen=True, slots=True)
class StaticSource:
    """A :class:`PublicationSource` over in-memory records.

    Exists so the publisher's own tests do not depend on the store implementation, and so a
    caller holding records from anywhere can publish them without writing an adapter.
    """

    _events: tuple[Mapping[str, Any], ...] = ()
    _corrections: tuple[Mapping[str, Any], ...] = ()
    _publishers: tuple[Mapping[str, Any], ...] = ()
    _source_documents: tuple[Mapping[str, Any], ...] = ()

    @classmethod
    def of(
        cls,
        events: Iterable[Mapping[str, Any]] = (),
        corrections: Iterable[Mapping[str, Any]] = (),
        publishers: Iterable[Mapping[str, Any]] = (),
        source_documents: Iterable[Mapping[str, Any]] = (),
    ) -> StaticSource:
        return cls(
            tuple(events), tuple(corrections), tuple(publishers), tuple(source_documents)
        )

    def events(self) -> Sequence[Mapping[str, Any]]:
        return self._events

    def corrections(self) -> Sequence[Mapping[str, Any]]:
        return self._corrections

    def publishers(self) -> Sequence[Mapping[str, Any]]:
        return self._publishers

    def source_documents(self) -> Sequence[Mapping[str, Any]]:
        """The full source records, for the per-document quotation limit. May be empty."""
        return self._source_documents


@dataclass(frozen=True, slots=True)
class PublicationResult:
    """What one build did.

    ``committed=False`` with a ``reason`` is a success, not a failure: a build that found
    nothing to publish and therefore published nothing did its job. Failures raise.
    """

    build_id: str
    manifest: dict[str, Any] = field(default_factory=dict)
    committed: bool = False
    commit: str | None = None
    base_commit: str | None = None
    written: tuple[str, ...] = ()
    message: str | None = None
    reason: str | None = None

    @property
    def subject(self) -> str | None:
        """The commit subject line, for logging and for the CLI."""
        return self.message.splitlines()[0] if self.message else None


def _source_policies(source: PublicationSource) -> dict[str, dict[str, Any]]:
    """Per-document access terms, keyed by source id, for the quotation gate.

    Duck-typed on purpose -- see the note on :class:`PublicationSource`. A store that cannot
    supply source documents returns nothing and the gate falls back to the schema ceiling,
    which is the conservative direction: the build is still bounded, just not by this
    document's own stricter limit.
    """
    getter = getattr(source, "source_documents", None)
    if getter is None:
        return {}
    policies: dict[str, dict[str, Any]] = {}
    for document in getter():
        if "quotation_limit" not in document and "redistribution" not in document:
            continue
        policies[str(document["id"])] = {
            "quotation_limit": document.get("quotation_limit"),
            "redistribution": document.get("redistribution"),
        }
    return policies


def _corrections_for_month(
    records: Iterable[Mapping[str, Any]], month: str
) -> list[Mapping[str, Any]]:
    return [r for r in records if str(r["published_at"])[:7] == month]


def _existing_correction_rows(repo: Path, path: str) -> list[Mapping[str, Any]]:
    """Correction records already committed for this month.

    Corrections are append-only (README line 432). A build that rendered only the batch's own
    corrections would truncate the month's file to whatever this run happened to know, which
    is silent history loss in the one artifact family whose whole purpose is that history is
    never silently rewritten.
    """
    target = repo / path
    if not target.is_file():
        return []
    return [
        json.loads(line)
        for line in target.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _reuse_unless(repo: Path, path: str, rendered: str, *, key: str) -> str:
    """Keep the committed bytes when only the build stamp would have moved.

    ``sources/registry.json`` carries ``generated_at``, so a freshly rendered copy is never
    byte-identical to the committed one even when the publisher list has not changed in
    months. Left alone, every single commit would carry a one-line timestamp diff on a file
    nobody touched -- noise in exactly the artifact consumers read to see whether the source
    set moved.

    So the *content* key is compared, and the committed text is reused when it matches. The
    artifact still goes through schema validation; it simply produces no diff. This is not
    applied to ``latest.*`` or ``rankings/*``, which are declared regenerated-wholesale views
    where churn is expected and contained (ADR-0006).
    """
    target = repo / path
    if not target.is_file():
        return rendered
    try:
        committed = json.loads(target.read_text(encoding="utf-8"))
        fresh = json.loads(rendered)
    except json.JSONDecodeError:
        return rendered
    if committed.get(key) == fresh.get(key):
        return target.read_text(encoding="utf-8")
    return rendered


def _with_derived_change_types(
    active: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, Any],
    repo: Path,
) -> list[Mapping[str, Any]]:
    """Stamp each active event with the change type the ledger will report for it.

    Three sources, in order of authority. This batch's manifest, if it classified the
    event. Otherwise the value on the event file already committed -- which is the last
    classification the publisher derived, and stays correct for an event nothing has
    touched in weeks. Only if neither exists does the store's own value stand, which is the
    first-publication case where there is nothing else to go on.

    Reading the repository again rather than threading ``previous_events`` down from
    :func:`publish` keeps :func:`plan_artifacts` callable on its own; the read is a few
    small files and happens once per build.
    """
    published = read_published_events(repo)
    out: list[Mapping[str, Any]] = []
    for event in active:
        event_id = str(event["id"])
        change = change_type_of(manifest, event_id)
        if change is None:
            change = published.get(event_id, {}).get("last_change_type")
        if change is None:
            out.append(event)
        else:
            out.append({**event, "last_change_type": change})
    return out


def plan_artifacts(
    source: PublicationSource,
    ctx: BuildContext,
    manifest: Mapping[str, Any],
    active: Sequence[Mapping[str, Any]],
    *,
    repo: Path,
    corrections: Sequence[Mapping[str, Any]] = (),
    ranking_plans: Mapping[str, RankingPlan] | None = None,
    window: ActiveWindow = ACTIVE_WINDOW,
) -> list[Artifact]:
    """Every file this build would write, as text, with the schema each validates against.

    ``corrections`` is passed in rather than read from the store so that this function and
    the classifier see exactly the same set. A correction the classifier excluded -- one dated
    after ``build_time`` -- must not be written either, or the ledger would carry a correction
    for a change it has not published.

    Pure with respect to the repository except for reading the existing corrections file --
    corrections accumulate, so the current month's artifact is a function of what is already
    committed plus what this batch adds.
    """
    events_by_id = {str(e["id"]): e for e in source.events()}
    artifacts: list[Artifact] = []

    # The feed projections must report the change type this build derived, not the one the
    # store happens to carry. `last_change_type` is derived and the manifest is
    # authoritative (BUILD_PLAN 2.4b); the event file is stamped from the manifest below, so
    # a summary built straight off the store record would make latest.json contradict the
    # very file it points at -- and a consumer filtering the feed by change type would be
    # filtering on a value nothing else in the build agrees with.
    active = _with_derived_change_types(active, manifest, repo)

    # Event files: only the ones this batch classified. Untouched events keep the bytes --
    # and the provenance -- of the build that last wrote them, which is the true attribution.
    for event_id in changed_event_ids(manifest):
        event = events_by_id[event_id]
        artifacts.append(
            Artifact(
                path=render.event_path(event),
                text=render.render_event_file(
                    event, ctx, change_type=change_type_of(manifest, event_id)
                ),
                schema="event",
            )
        )

    artifacts.append(
        Artifact("latest.json", render.render_latest_json(active, ctx, window), "latest")
    )
    artifacts.append(
        Artifact("latest.jsonl", render.render_latest_jsonl(active, ctx), None)
    )
    artifacts.append(
        Artifact("latest.md", render.render_latest_md(active, ctx, window), None)
    )
    artifacts.append(
        Artifact(ctx.update_path, canonical_jsonl([manifest]), "update")
    )
    artifacts.append(
        Artifact(
            "sources/registry.json",
            _reuse_unless(
                repo,
                "sources/registry.json",
                render.render_source_registry(source.publishers(), ctx),
                key="publishers",
            ),
            "source-registry",
        )
    )
    artifacts.append(
        Artifact(
            f"digests/daily/{ctx.date}.md", render.render_digest(active, ctx), None
        )
    )

    for profile, plan in sorted((ranking_plans or {}).items()):
        artifacts.append(
            Artifact(
                f"rankings/{profile}.json",
                render.render_rankings(active, ctx, profile=profile, plan=plan),
                "ranking",
            )
        )

    # One file per month touched, merged with whatever is already committed there.
    months = stable_unique(sorted(str(c["published_at"])[:7] for c in corrections))
    for month in months:
        path = f"corrections/{month}.jsonl"
        rows = [
            *_existing_correction_rows(repo, path),
            *_corrections_for_month(corrections, month),
        ]
        artifacts.append(Artifact(path, render.render_corrections(rows, ctx), "correction"))

    return artifacts


def publish(
    store: PublicationSource,
    repo_path: Path | str,
    ctx: BuildContext,
    *,
    ranking_plans: Mapping[str, RankingPlan] | None = None,
    window: ActiveWindow = ACTIVE_WINDOW,
) -> PublicationResult:
    """Publish one batch into ``repo_path`` and return what happened.

    ``ranking_plans`` maps a profile name to the weights and per-event component breakdown
    that ``gitnews.ranking`` computed. It is optional because the publisher does not own
    ranking: passing nothing publishes no ranking files rather than inventing a weight table,
    which would give the repository two ranking implementations free to disagree. Everything
    time-dependent in those files -- ``freshness``, ``rank_score``, the resulting order -- is
    still computed here, because time enters this system only through ``ctx``.

    Raises :class:`~gitnews.publisher.gitio.PublicationAborted` if any artifact fails its
    schema or any integrity check fails -- including the quotation gate, which refuses a
    build that would republish more of one source document than that document's terms
    permit. Nothing is written in that case.
    """
    repo = Path(repo_path)

    previous_events = read_published_events(repo)
    previous_window = read_published_window(repo)
    base_commit = head_commit(repo, commit_env(ctx))

    active = render.select_active(store.events(), ctx, window)
    corrections = [c for c in store.corrections() if str(c["published_at"]) <= ctx.build_time]

    # Only corrections this batch is publishing for the first time make an event `corrected`.
    # Re-listing every historical correction would re-classify the same event as corrected on
    # every build for the rest of its life.
    #
    # A set is safe here because it is only ever membership-tested. `fresh_corrections` below
    # preserves the order of `corrections`, so no set iteration reaches published output.
    already = {
        str(row["id"])
        for month in stable_unique(sorted(str(c["published_at"])[:7] for c in corrections))
        for row in _existing_correction_rows(repo, f"corrections/{month}.jsonl")
    }
    fresh_corrections = [c for c in corrections if str(c["id"]) not in already]

    manifest = build_manifest(
        previous_events,
        active,
        ctx,
        previous_window=previous_window,
        corrections=fresh_corrections,
        base_commit=base_commit,
    )

    if not should_commit(manifest):
        return PublicationResult(
            build_id=ctx.build_id,
            manifest=manifest,
            committed=False,
            base_commit=base_commit,
            reason="no changes in this batch",
        )

    artifacts = plan_artifacts(
        store,
        ctx,
        manifest,
        active,
        repo=repo,
        corrections=corrections,
        ranking_plans=ranking_plans,
        window=window,
    )
    message = commit_message(manifest, ctx)

    result: TransactionResult = transact(
        repo,
        artifacts,
        manifest,
        message,
        ctx,
        source_policies=_source_policies(store),
    )

    return PublicationResult(
        build_id=ctx.build_id,
        manifest=manifest,
        committed=result.committed,
        commit=result.commit,
        base_commit=result.base_commit,
        written=result.written,
        message=message if result.committed else None,
        reason=result.reason,
    )
