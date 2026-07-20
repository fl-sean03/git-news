"""The ``gitnews`` command line, in local-repository mode.

This is the consumer side of the Phase 1 proof. Guide §35.8 requires showing that a client
inspecting only the latest diff can correctly reconstruct what changed; these commands are
what does the inspecting, so they read the **published repository and nothing else**. The
package never imports :mod:`gitnews.store` or the fixture corpus, and
``tests/unit/test_cli_isolation.py`` fails the build if it starts to. A prover with access to
the database proves nothing.

Two output modes with different promises. Human output is for reading and may be rearranged
whenever it reads better. ``--json`` is an interface: canonical JSON, sorted keys, and a
stable envelope carrying ``command`` and ``data_status`` on every payload, so a script can
tell what it is holding and whether the data is synthetic without inspecting the contents.

Exit codes are the contract for automation:

===== =========================================================================
``0`` the command succeeded, including when the answer was "nothing matched"
``1`` the command failed -- bad arguments, unreadable repository, missing record
``2`` the command exists but is not implemented in this build (needs the relay)
``3`` ``validate`` found an artifact that does not satisfy the public schemas
===== =========================================================================

``2`` is distinct from ``1`` on purpose. A caller scripting against this CLI has to be able
to tell "you asked for something wrong" from "this build cannot do that yet", because only
the second is fixed by upgrading (STATUS.md).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, Optional

import typer

from gitnews.core import shift, sorted_records

from gitnews.cli import format as fmt
from gitnews.cli.repo import (
    MANIFEST_BUCKETS,
    SYMBOL_ORDER,
    Change,
    Repository,
    RepositoryError,
    Update,
    as_timestamp,
    enum_values,
    parse_commit_range,
    parse_duration,
    summarize,
)
from gitnews.cli.validate import validate_repository

__all__ = ["app", "main"]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NOT_IMPLEMENTED = 2
EXIT_VALIDATION = 3

#: The one message every unbuilt command prints. Identical across all four so that a wrapper
#: script can recognise it without matching four spellings, and so nobody is left wondering
#: whether a different phrasing meant a different kind of unavailable.
NOT_IMPLEMENTED = "not implemented: requires the relay (see STATUS.md)"

app = typer.Typer(
    name="gitnews",
    help=(
        "Read a published GIT News ledger from a local clone. "
        "Every command works offline against the repository on disk."
    ),
    no_args_is_help=True,
    add_completion=False,
    # Tracebacks are Typer's decision by default; turned off because a stack trace is never
    # the right answer to "that repository has no latest.json".
    pretty_exceptions_enable=False,
)


@dataclass(frozen=True, slots=True)
class State:
    """Global options, resolved once on the callback."""

    repo_path: Path
    json_out: bool
    now: str | None

    def open(self) -> Repository:
        return Repository(self.repo_path)

    def wants_json(self, local: bool) -> bool:
        """``--json`` is accepted before or after the subcommand; either turns it on."""
        return self.json_out or local

    def anchor(self, repo: Repository) -> str:
        """The instant ``--since`` counts back from.

        ``--now`` overrides, which exists for exactly two callers: a test pinning the clock,
        and an operator asking what a consumer would have seen at some past moment.
        """
        return as_timestamp(self.now) if self.now else repo.anchor()


@app.callback()
def main(
    ctx: typer.Context,
    repo: Path = typer.Option(
        Path("."), "--repo", metavar="PATH", help="Path to the ledger clone. Defaults to the working directory."
    ),
    json_out: bool = typer.Option(
        False, "--json", help="Emit canonical JSON instead of human output."
    ),
    now: Optional[str] = typer.Option(
        None,
        "--now",
        metavar="TIMESTAMP",
        help=(
            "Anchor relative durations here instead of at the feed's last publication. "
            "RFC 3339, UTC, second precision."
        ),
    ),
) -> None:
    """Read a published GIT News ledger."""
    ctx.obj = State(repo_path=repo, json_out=json_out, now=now)


def _state(ctx: typer.Context) -> State:
    """The resolved global options.

    Reconstructed with defaults when absent, so that calling a command function directly --
    as a test or an embedding caller might -- does not require a Click context.
    """
    if isinstance(ctx.obj, State):
        return ctx.obj
    return State(repo_path=Path("."), json_out=False, now=None)


@contextmanager
def _guard() -> Iterator[None]:
    """Turn expected failures into exit code 1 with a one-line message.

    ``ValueError`` is caught broadly because every input validator this CLI reaches -- the
    timestamp parser, the identifier parser, the schema loader -- reports a bad value that
    way, and a user who typed ``--since 2 hours`` should see a sentence rather than a
    traceback. ``typer.Exit`` is not a ``ValueError``, so deliberate exits pass through.
    """
    try:
        yield
    except (RepositoryError, ValueError, OSError) as exc:
        fmt.error(str(exc))
        raise typer.Exit(EXIT_ERROR) from exc


def _emit(state: State, local_json: bool, payload: Mapping[str, Any], render: Any) -> None:
    if state.wants_json(local_json):
        fmt.emit_json(payload)
    else:
        fmt.emit(render(payload))


def _not_implemented(detail: str) -> NoReturn:
    fmt.error(NOT_IMPLEMENTED)
    fmt.error(detail)
    raise typer.Exit(EXIT_NOT_IMPLEMENTED)


# --------------------------------------------------------------------------------------
# filtering
# --------------------------------------------------------------------------------------


def _check_enum(values: Sequence[str], enum_name: str, option: str) -> list[str]:
    """Reject a value outside a published enum, naming the alternatives.

    Checked against ``common.defs.json`` rather than a local list, and skipped entirely when
    the schemas are not on disk -- see :func:`gitnews.cli.repo.enum_values`. A typo in
    ``--topic`` would otherwise return an empty feed, which is indistinguishable from a quiet
    news day and is the worst possible way to fail.
    """
    allowed = enum_values(enum_name)
    if not allowed:
        return list(values)
    for value in values:
        if value not in allowed:
            raise RepositoryError(
                f"{option}: {value!r} is not a published {enum_name}. "
                f"Choose from: {', '.join(allowed)}."
            )
    return list(values)


def _check_change_types(values: Sequence[str]) -> list[str]:
    for value in values:
        if value not in MANIFEST_BUCKETS:
            raise RepositoryError(
                f"--change-type: {value!r} is not a change type. "
                f"Choose from: {', '.join(MANIFEST_BUCKETS)}."
            )
    return list(values)


def _matches_filters(
    record: Mapping[str, Any],
    *,
    topics: Sequence[str],
    statuses: Sequence[str],
    min_importance: float | None,
) -> bool:
    """Topic and status filters are OR within a field and AND across fields.

    ``--topic technology --topic science`` means either topic; adding ``--status confirmed``
    narrows that set rather than widening it. This is the only reading under which repeating
    an option is useful, and it matches how the same flags behave in every other feed tool.
    """
    if topics and not (set(record.get("topics") or ()) & set(topics)):
        return False
    if statuses and str(record.get("status")) not in statuses:
        return False
    return not (
        min_importance is not None and float(record.get("importance", 0.0)) < min_importance
    )


def _filters_payload(
    *,
    topics: Sequence[str] = (),
    statuses: Sequence[str] = (),
    change_types: Sequence[str] = (),
    min_importance: float | None = None,
    limit: int | None = None,
    entity: str | None = None,
    since: str | None = None,
) -> dict[str, Any]:
    """The filter block echoed back in every payload.

    Echoed rather than omitted because a consumer holding a result set with three events in
    it cannot otherwise tell whether the feed had three events or whether their own filter
    removed the rest.
    """
    return {
        "change_type": list(change_types),
        "entity": entity,
        "limit": limit,
        "min_importance": min_importance,
        "since": since,
        "status": list(statuses),
        "topic": list(topics),
    }


# --------------------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------------------


@app.command()
def latest(
    ctx: typer.Context,
    topic: Optional[list[str]] = typer.Option(None, "--topic", help="Only events carrying this topic. Repeatable."),
    status: Optional[list[str]] = typer.Option(None, "--status", help="Only events in this status. Repeatable."),
    min_importance: Optional[float] = typer.Option(None, "--min-importance", help="Only events at or above this importance."),
    limit: Optional[int] = typer.Option(None, "--limit", help="Show at most this many events."),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show the active feed, in published rank order."""
    with _guard():
        state = _state(ctx)
        repo = state.open()
        document = repo.latest()
        topics = _check_enum(topic or (), "Topic", "--topic")
        statuses = _check_enum(status or (), "EventStatus", "--status")

        rows = [
            summary
            for summary in repo.summaries()
            if _matches_filters(
                summary, topics=topics, statuses=statuses, min_importance=min_importance
            )
        ]
        if limit is not None:
            rows = rows[: max(limit, 0)]

        _emit(
            state,
            json_out,
            {
                "build_id": document.get("build_id"),
                "command": "latest",
                "count": len(rows),
                "data_status": document.get("data_status", repo.data_status()),
                "events": rows,
                "filters": _filters_payload(
                    topics=topics,
                    statuses=statuses,
                    min_importance=min_importance,
                    limit=limit,
                ),
                "generated_at": document.get("generated_at"),
                "schema_version": document.get("schema_version"),
                "window": document.get("window"),
            },
            fmt.render_latest,
        )


@app.command()
def diff(
    ctx: typer.Context,
    since: Optional[str] = typer.Option(None, "--since", metavar="DURATION", help="Batches published in the last 30m / 2h / 7d, counted back from the feed's last publication."),
    from_: Optional[str] = typer.Option(None, "--from", metavar="TIMESTAMP", help="Start of an explicit time range (exclusive)."),
    to: Optional[str] = typer.Option(None, "--to", metavar="TIMESTAMP", help="End of an explicit time range (inclusive). Defaults to the feed's last publication."),
    commits: Optional[str] = typer.Option(None, "--commits", metavar="A..B", help="Batches introduced by a Git commit range."),
    topic: Optional[list[str]] = typer.Option(None, "--topic", help="Only changes to events carrying this topic. Repeatable."),
    min_importance: Optional[float] = typer.Option(None, "--min-importance", help="Only changes to events at or above this importance."),
    change_type: Optional[list[str]] = typer.Option(None, "--change-type", help="Only these change types. Repeatable."),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show what changed. With no range, reports the single most recent batch.

    That default is guide §35.8's case exactly: an agent that pulls and asks what moved
    should get the latest diff without having to describe it.
    """
    with _guard():
        state = _state(ctx)
        repo = state.open()
        topics = _check_enum(topic or (), "Topic", "--topic")
        wanted = _check_change_types(change_type or ())

        updates, span = _resolve_range(state, repo, since=since, start=from_, end=to, commits=commits)

        changes: list[Change] = []
        for update in updates:
            changes.extend(update.changes())
        if wanted:
            changes = [c for c in changes if c.change_type in wanted]

        rows = _describe_changes(repo, changes, topics=topics, min_importance=min_importance)

        # Both tallies are derived from the rows actually reported, never recomputed from the
        # unfiltered set: a summary line that counted changes the output does not list would
        # be the one number a reader is most likely to quote and least able to check.
        counts = {bucket: 0 for bucket in MANIFEST_BUCKETS}
        for row in rows:
            counts[str(row["change_type"])] += 1
        symbols = {symbol: 0 for symbol in SYMBOL_ORDER}
        for row in rows:
            if row["symbol"]:
                symbols[str(row["symbol"])] += 1

        payload = {
            "command": "diff",
            "count": len(rows),
            "counts": counts,
            "changes": rows,
            "data_status": repo.data_status(),
            "filters": _filters_payload(
                topics=topics,
                change_types=wanted,
                min_importance=min_importance,
                since=since,
            ),
            "range": span,
            "symbols": symbols,
            "updates": [_update_payload(u) for u in updates],
        }
        _emit(state, json_out, payload, fmt.render_diff)


def _resolve_range(
    state: State,
    repo: Repository,
    *,
    since: str | None,
    start: str | None,
    end: str | None,
    commits: str | None,
) -> tuple[list[Update], dict[str, Any]]:
    """Pick the batches a ``diff`` invocation is about, and describe the choice.

    The three selectors are mutually exclusive rather than combined. ``--since 2h --commits
    A..B`` has no defensible meaning -- one is a statement about publication time and the
    other about history, and they can disagree -- so it is refused instead of resolved by
    precedence, which would silently ignore one of the two things the user asked for.
    """
    chosen = [name for name, value in (("--since", since), ("--from/--to", start or end), ("--commits", commits)) if value]
    if len(chosen) > 1:
        raise RepositoryError(
            f"choose one range selector, not {len(chosen)}: {', '.join(chosen)}."
        )

    if commits:
        first, last = parse_commit_range(commits)
        return repo.updates_in_range(first, last), {
            "commits": commits,
            "from": None,
            "to": None,
        }

    if since:
        hours = parse_duration(since)
        anchor = state.anchor(repo)
        return repo.updates_since(hours, anchor=anchor), {
            "commits": None,
            "from": shift(anchor, hours=-hours),
            "since": since,
            "to": anchor,
        }

    if start or end:
        if not start:
            raise RepositoryError("--to requires --from; a range needs both ends.")
        lower = as_timestamp(start)
        upper = as_timestamp(end) if end else state.anchor(repo)
        if upper < lower:
            raise RepositoryError(f"--to ({upper}) precedes --from ({lower}).")
        return repo.updates_between(lower, upper), {
            "commits": None,
            "from": lower,
            "to": upper,
        }

    update = repo.latest_update()
    return [update], {
        "commits": None,
        "from": None,
        "to": update.published_at,
        "update_id": update.id,
    }


def _update_payload(update: Update) -> dict[str, Any]:
    return {
        "base_commit": update.base_commit,
        "build_id": update.build_id,
        "counts": dict(update.record.get("counts", {})),
        "id": update.id,
        "path": update.path,
        "published_at": update.published_at,
    }


def _describe_changes(
    repo: Repository,
    changes: Sequence[Change],
    *,
    topics: Sequence[str],
    min_importance: float | None,
) -> list[dict[str, Any]]:
    """Attach event detail to each change, then apply the event-level filters.

    Filtering happens after resolution because the manifest carries only ids: ``--topic
    politics`` is a question about the event, and answering it means opening the file. An
    event whose file is not in this clone is *dropped* when such a filter is active and
    *kept* when none is, since "cannot confirm it matches" and "no condition to match" are
    different answers.
    """
    resolved: dict[str, dict[str, Any] | None] = {}
    rows: list[dict[str, Any]] = []
    filtering = bool(topics) or min_importance is not None

    for change in changes:
        if change.event_id not in resolved:
            try:
                path = repo.event_file(change.event_id)
                resolved[change.event_id] = summarize(repo.event(change.event_id), path)
            except RepositoryError:
                resolved[change.event_id] = None
        detail = resolved[change.event_id]

        if detail is None:
            if filtering:
                continue
            rows.append(
                {
                    "change_type": change.change_type,
                    "event_id": change.event_id,
                    "published_at": change.published_at,
                    "symbol": change.symbol,
                    "update_id": change.update_id,
                }
            )
            continue

        if not _matches_filters(
            detail, topics=topics, statuses=(), min_importance=min_importance
        ):
            continue

        rows.append(
            {
                "change_type": change.change_type,
                "event_id": change.event_id,
                "headline": detail["headline"],
                "importance": detail["importance"],
                "path": detail["path"],
                "published_at": change.published_at,
                "status": detail["status"],
                "symbol": change.symbol,
                "topics": detail["topics"],
                "update_id": change.update_id,
            }
        )

    # published_at ascending, then the manifest's own bucket order, then id. Chronological
    # because a diff reads as a changelog; total because two of the three keys can tie.
    order = {bucket: index for index, bucket in enumerate(MANIFEST_BUCKETS)}
    return sorted_records(
        rows,
        key=lambda r: (
            str(r["published_at"]),
            order[str(r["change_type"])],
            str(r["event_id"]),
        ),
    )


@app.command()
def event(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., metavar="EVENT_ID", help="A prefixed ULID, for example evt_01K0A2Z6RMTH7N4J9W8G5A2E01."),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show one full event record: claims, sources, entities and provenance."""
    with _guard():
        state = _state(ctx)
        repo = state.open()
        path = repo.event_file(event_id)
        record = repo.event(event_id)
        payload = {
            "command": "event",
            "data_status": record.get("data_status", repo.data_status()),
            "event": record,
            "path": path,
        }
        if state.wants_json(json_out):
            fmt.emit_json(payload)
        else:
            fmt.emit(fmt.render_event(record, path))


@app.command()
def history(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., metavar="EVENT_ID"),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show every committed version of one event, oldest first.

    Read from ``git log`` over that event's file path -- the same history
    ``git log -p -- events/...`` shows, decoded into the fields that changed.
    """
    with _guard():
        state = _state(ctx)
        repo = state.open()
        path = repo.event_file(event_id)
        entries = repo.history(event_id)
        payload = {
            "command": "history",
            "count": len(entries),
            "data_status": repo.data_status(),
            "event_id": event_id,
            "path": path,
            "versions": [
                {
                    "commit": e.commit,
                    "committed_at": e.committed_at,
                    "confidence": e.confidence,
                    "headline": e.headline,
                    "importance": e.importance,
                    "last_change_type": e.last_change_type,
                    "last_updated": e.last_updated,
                    "status": e.status,
                    "subject": e.subject,
                    "version": e.version,
                }
                for e in entries
            ],
        }
        _emit(state, json_out, payload, fmt.render_history)


@app.command()
def search(
    ctx: typer.Context,
    query: Optional[str] = typer.Argument(None, metavar="QUERY", help="Case-insensitive text to look for."),
    entity: Optional[str] = typer.Option(None, "--entity", help="Only events naming this entity."),
    topic: Optional[list[str]] = typer.Option(None, "--topic", help="Only events carrying this topic. Repeatable."),
    since: Optional[str] = typer.Option(None, "--since", metavar="DURATION", help="Only events updated within this window of the feed's last publication."),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Search event records held in this clone.

    Substring matching over headline, summary, claim text, entity names and slug. Deliberately
    not ranked by relevance: results come back in importance order, because a ledger's job is
    to say which matching event mattered most, and a relevance score would be an opaque number
    in a product whose whole argument is that its numbers are inspectable.
    """
    with _guard():
        state = _state(ctx)
        repo = state.open()
        topics = _check_enum(topic or (), "Topic", "--topic")
        if not (query or entity or topics):
            raise RepositoryError(
                "nothing to search for: give a QUERY, or --entity, or --topic."
            )

        floor = None
        if since:
            floor = shift(state.anchor(repo), hours=-parse_duration(since))

        results: list[dict[str, Any]] = []
        for path, record in repo.events():
            if floor is not None and str(record.get("last_updated", "")) < floor:
                continue
            if topics and not (set(record.get("topics") or ()) & set(topics)):
                continue
            if entity and not _names_entity(record, entity):
                continue
            matched = _matched_fields(record, query) if query else ["*"]
            if query and not matched:
                continue
            summary = summarize(record, path)
            summary["matched"] = matched
            results.append(summary)

        payload = {
            "command": "search",
            "count": len(results),
            "data_status": repo.data_status(),
            "filters": _filters_payload(topics=topics, entity=entity, since=since),
            "query": query,
            # importance desc, last_updated desc, id asc -- the feed's order minus the
            # freshness term, which cannot be computed without a clock.
            "results": sorted_records(
                results,
                key=lambda r: (-float(r["importance"]), _descending(str(r["last_updated"])), str(r["id"])),
            ),
        }
        _emit(state, json_out, payload, fmt.render_search)


def _descending(timestamp: str) -> str:
    """Sort key that reverses a fixed-width timestamp inside an ascending sort.

    Character-wise complement rather than a parsed epoch negation: it keeps the whole sort key
    a tuple of comparable primitives, and canonical timestamps are fixed-width and
    zero-padded, so their lexical order is their chronological order.
    """
    return "".join(chr(0x7E - ord(c)) for c in timestamp)


def _matched_fields(record: Mapping[str, Any], query: str) -> list[str]:
    needle = query.casefold()
    found: list[str] = []
    if needle in str(record.get("headline", "")).casefold():
        found.append("headline")
    if needle in str(record.get("summary", "")).casefold():
        found.append("summary")
    if any(needle in str(c.get("text", "")).casefold() for c in record.get("claims", ())):
        found.append("claims")
    if any(needle in str(e.get("name", "")).casefold() for e in record.get("entities", ())):
        found.append("entities")
    if needle in str(record.get("slug", "")).casefold():
        found.append("slug")
    return found


def _names_entity(record: Mapping[str, Any], entity: str) -> bool:
    needle = entity.casefold()
    return any(
        needle in str(e.get("name", "")).casefold() or needle in str(e.get("id", "")).casefold()
        for e in record.get("entities", ())
    )


@app.command()
def corrections(
    ctx: typer.Context,
    since: Optional[str] = typer.Option(None, "--since", metavar="DURATION", help="Only corrections published within this window of the feed's last publication."),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show the correction record stream, oldest first."""
    with _guard():
        state = _state(ctx)
        repo = state.open()
        rows = repo.corrections()
        if since:
            floor = shift(state.anchor(repo), hours=-parse_duration(since))
            rows = [r for r in rows if str(r["published_at"]) > floor]
        _emit(
            state,
            json_out,
            {
                "command": "corrections",
                "corrections": rows,
                "count": len(rows),
                "data_status": repo.data_status(),
                "filters": _filters_payload(since=since),
            },
            fmt.render_corrections,
        )


@app.command()
def sources(
    ctx: typer.Context,
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Show the publisher registry: tier, independence group and ownership."""
    with _guard():
        state = _state(ctx)
        repo = state.open()
        registry = repo.registry()
        publishers = list(registry.get("publishers", ()))
        _emit(
            state,
            json_out,
            {
                "command": "sources",
                "count": len(publishers),
                "data_status": registry.get("data_status", repo.data_status()),
                "generated_at": registry.get("generated_at"),
                "publishers": publishers,
                "schema_version": registry.get("schema_version"),
            },
            fmt.render_sources,
        )


@app.command("explain-rank")
def explain_rank(
    ctx: typer.Context,
    event_id: str = typer.Argument(..., metavar="EVENT_ID"),
    profile: str = typer.Option("global", "--profile", help="Weighting profile to explain under."),
    with_rank_score: bool = typer.Option(
        False,
        "--with-rank-score",
        help="Also show freshness and rank_score, read from this profile's published ranking file.",
    ),
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Break one event's importance into its thirteen published contributions.

    The tree is the README's (lines 506-514). The time-dependent block is opt-in, and its
    ``freshness`` is *read from* ``rankings/<profile>.json`` rather than recomputed: freshness
    decays against a build time, and this command has no clock (ADR-0006).

    ``rank_score`` is then recomputed from that freshness and the importance this tree just
    explained, rather than copied from the ranking file. The two agree for ``global`` and can
    differ for a topic profile, and where they differ the recomputed one is the number this
    output is entitled to print -- a tree whose stated arithmetic does not produce its own
    stated answer is worse than no tree, and reproducing the published number would do exactly
    that.
    """
    with _guard():
        from gitnews.ranking import explain
        from gitnews.ranking import rank_score as compute_rank_score

        state = _state(ctx)
        repo = state.open()
        record = repo.event(event_id)
        explanation = explain(record, profile)

        freshness: float | None = None
        rank_score: float | None = None
        if with_rank_score:
            entry = repo.ranking_entry(profile, event_id)
            if entry is None:
                raise RepositoryError(
                    f"{event_id} is not ranked in rankings/{profile}.json, so this repository "
                    f"publishes no freshness for it."
                )
            freshness = float(entry["freshness"])
            rank_score = compute_rank_score(explanation.importance, freshness)

        tree = explanation.render_tree(freshness=freshness)
        if state.wants_json(json_out):
            fmt.emit_json(
                {
                    "command": "explain-rank",
                    "components": explanation.components(),
                    "data_status": record.get("data_status", repo.data_status()),
                    "event_id": explanation.event_id,
                    "freshness": freshness,
                    "importance": explanation.importance,
                    "profile": explanation.profile,
                    "published_total": explanation.published_total,
                    "rank_score": rank_score,
                    "tree": tree,
                }
            )
            return
        banner = fmt.banner(str(record.get("data_status", repo.data_status())))
        fmt.emit(f"{banner}\n{tree}" if banner else tree)


@app.command()
def validate(
    ctx: typer.Context,
    json_out: bool = typer.Option(False, "--json", help="Emit canonical JSON."),
) -> None:
    """Validate every published artifact against the public schemas.

    Exits 3 on any failure. This is what CI runs on a clone, and what guide §26.2's
    "zero invalid-schema commits" is measured with.
    """
    with _guard():
        state = _state(ctx)
        repo = state.open()
        report = validate_repository(repo)
        payload = report.as_dict(data_status=repo.data_status())
        _emit(state, json_out, payload, fmt.render_validation)
        if not report.ok:
            raise typer.Exit(EXIT_VALIDATION)


# --------------------------------------------------------------------------------------
# declared but not built
# --------------------------------------------------------------------------------------
#
# These exist so the surface the README advertises is discoverable in `--help`, and so asking
# for one gets an accurate answer rather than "no such command". They are not stubbed with
# approximations: a `pull` that shelled out to `git pull` would work against a repository
# nobody publishes yet, and a `subscribe` that wrote a local file would look like it had
# registered a subscription somewhere. Both would be lies with a zero exit code.


@app.command()
def pull(ctx: typer.Context) -> None:
    """Fetch the latest published state. Not implemented in this build."""
    _not_implemented(
        "There is no published remote to pull from yet. Use `git pull` on a clone you "
        "already have, then read it with `gitnews latest` and `gitnews diff`."
    )


@app.command()
def watch(ctx: typer.Context) -> None:
    """Stream updates as they publish. Not implemented in this build."""
    _not_implemented(
        "Continuous delivery needs the webhook/SSE relay, which is not built. Poll a clone "
        "with `gitnews diff` instead."
    )


@app.command()
def mirror(ctx: typer.Context) -> None:
    """Replicate the ledger to another remote. Not implemented in this build."""
    _not_implemented(
        "Mirroring needs a published upstream, which does not exist yet. The eventual "
        "procedure is plain `git clone --mirror` and `git push --mirror`."
    )


@app.command()
def subscribe(ctx: typer.Context) -> None:
    """Register a filtered webhook subscription. Not implemented in this build."""
    _not_implemented(
        "Subscriptions are registered with the relay, which is not built. No subscription "
        "was created."
    )


if __name__ == "__main__":  # pragma: no cover
    app()
