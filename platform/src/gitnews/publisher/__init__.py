"""Deterministic publication: store state in, a Git commit out.

The layer the Phase 1 exit gate is about. Given a fixed database snapshot, two runs of
:func:`~gitnews.publisher.build.publish` produce byte-identical repository output, and the
resulting Git diff reflects exactly what changed (guide §16.2, BUILD_PLAN 1.3).

The package holds no clock and no entropy. Time and identity arrive as a
:class:`~gitnews.publisher.context.BuildContext`, renderers are pure functions from records
to text, and the git transaction runs under an environment that pins both commit dates and
routes machine-local config to ``/dev/null``. Every one of those is load-bearing: any single
exception makes two builds of the same data produce two different repositories.
"""

from __future__ import annotations

from gitnews.publisher.build import (
    PublicationResult,
    PublicationSource,
    StaticSource,
    plan_artifacts,
    publish,
)
from gitnews.publisher.commit import (
    SYMBOLS,
    commit_body,
    commit_message,
    commit_subject,
    should_commit,
    symbol_counts,
)
from gitnews.publisher.context import BuildContext
from gitnews.publisher.gitio import (
    Artifact,
    GitError,
    PublicationAborted,
    TransactionResult,
    transact,
)
from gitnews.publisher.manifest import (
    CHANGE_TYPES,
    MANIFEST_BUCKETS,
    build_manifest,
    change_type_of,
    changed_event_ids,
    classify_event,
    has_changes,
)
from gitnews.publisher.render import (
    ACTIVE_WINDOW,
    ActiveWindow,
    RankingPlan,
    event_path,
    event_summary,
    freshness_at,
    rank_score_for,
    render_corrections,
    render_digest,
    render_event_file,
    render_latest_json,
    render_latest_jsonl,
    render_latest_md,
    render_rankings,
    render_source_registry,
    select_active,
)

__all__ = [
    "ACTIVE_WINDOW",
    "CHANGE_TYPES",
    "MANIFEST_BUCKETS",
    "SYMBOLS",
    "ActiveWindow",
    "Artifact",
    "BuildContext",
    "GitError",
    "PublicationAborted",
    "PublicationResult",
    "PublicationSource",
    "RankingPlan",
    "StaticSource",
    "TransactionResult",
    "build_manifest",
    "change_type_of",
    "changed_event_ids",
    "classify_event",
    "commit_body",
    "commit_message",
    "commit_subject",
    "event_path",
    "event_summary",
    "freshness_at",
    "has_changes",
    "plan_artifacts",
    "publish",
    "rank_score_for",
    "render_corrections",
    "render_digest",
    "render_event_file",
    "render_latest_json",
    "render_latest_jsonl",
    "render_latest_md",
    "render_rankings",
    "render_source_registry",
    "select_active",
    "should_commit",
    "symbol_counts",
    "transact",
]
