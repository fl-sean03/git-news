"""Human rendering for the CLI. Two audiences, two contracts.

``--json`` output is a **stable interface**: canonical JSON, sorted keys, a declared envelope,
and no decoration. Scripts parse it, so it changes only when the contract does. Everything in
this module is the other half -- text for a person reading a terminal, which is allowed to be
rearranged whenever it reads better. Nothing here is ever parsed by anything.

**Rich is optional and only ever cosmetic.** It ships as a Typer dependency, but the CLI must
work identically without it, so it is imported defensively and used only for colour. Styling
is additionally suppressed when stdout is not a terminal: piping ``gitnews latest`` into
``less`` or into a test assertion must produce the same bytes on every machine, and a library
that decided to wrap at the terminal width would make that false. ``NO_COLOR`` is honoured
(https://no-color.org).

**Synthetic data announces itself.** :func:`banner` is printed by every command that shows
artifact content from a ``data_status: fixture`` ledger. This repository is public and
synthetic events that read like news must never be mistakable for news (BUILD_PLAN 2.10) --
so the label is a property of the renderer, not something each command remembers to add.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

from gitnews.core import canonical_json

from gitnews.cli.repo import SYMBOL_ORDER

__all__ = [
    "FIXTURE_MARKER",
    "banner",
    "emit",
    "emit_json",
    "error",
    "render_corrections",
    "render_diff",
    "render_event",
    "render_history",
    "render_latest",
    "render_search",
    "render_sources",
    "render_validation",
]

try:  # pragma: no cover - exercised by whichever environment the user has
    from rich.console import Console as _RichConsole
    from rich.markup import escape as _rich_escape

    HAS_RICH = True
except ImportError:  # pragma: no cover
    _RichConsole = None  # type: ignore[assignment]
    _rich_escape = None  # type: ignore[assignment]
    HAS_RICH = False

#: Machine-findable marker on the synthetic-data banner. A grep for this string over a
#: consumer's captured output answers "did I ever store fixture data thinking it was real",
#: which is the question BUILD_PLAN 2.10 exists to keep answerable.
FIXTURE_MARKER: Final = "SYNTHETIC DATA"

_STATUS_STYLE: Final[Mapping[str, str]] = {
    "signal": "dim",
    "developing": "yellow",
    "confirmed": "green",
    "disputed": "magenta",
    "resolved": "cyan",
    "retracted": "red",
    "dismissed": "dim",
}

_SYMBOL_STYLE: Final[Mapping[str, str]] = {
    "+": "green",
    "~": "yellow",
    "!": "red",
    "-": "dim",
}

_INDENT: Final = "   "


# --------------------------------------------------------------------------------------
# output plumbing
# --------------------------------------------------------------------------------------


def styled() -> bool:
    """Whether this invocation may emit colour.

    Three conditions, all required. Rich must be installed; stdout must be a terminal, so
    redirected output is byte-stable; and ``NO_COLOR`` must be unset.
    """
    if not HAS_RICH or os.environ.get("NO_COLOR"):
        return False
    try:
        return bool(sys.stdout.isatty())
    except (AttributeError, ValueError):  # a closed or exotic stream
        return False


def _esc(value: object) -> str:
    """Escape free text that is about to be interpolated into a styled line.

    Rich parses square brackets as markup, so a headline containing ``[UPDATED]`` would
    either vanish or raise. Applied to every value that originates in published content --
    headlines, summaries, publisher names, correction reasons -- and not to identifiers,
    timestamps or numbers, whose formats are regex-constrained at the schema boundary and
    cannot contain a bracket.
    """
    text = str(value)
    return _rich_escape(text) if styled() and _rich_escape is not None else text


def _style(text: str, style: str) -> str:
    return f"[{style}]{text}[/{style}]" if styled() and style else text


def emit(text: str) -> None:
    """Write human output.

    Routed through Rich when it is doing something -- interpreting the markup ``_style``
    produced -- and through ``print`` otherwise. ``soft_wrap`` keeps Rich from re-flowing
    lines to the terminal width, which would break the alignment of the explain-rank tree.
    """
    if styled() and _RichConsole is not None:
        _RichConsole(highlight=False, soft_wrap=True).print(text)
        return
    print(text)


def emit_json(payload: Any) -> None:
    """Write machine output: canonical JSON, straight to stdout.

    Deliberately not routed through Rich under any circumstance. A console that soft-wrapped,
    highlighted or themed a JSON document would corrupt it, and the whole value of ``--json``
    is that its bytes are predictable.
    """
    sys.stdout.write(canonical_json(payload))


def error(message: str) -> None:
    """Write a failure to stderr, so it never contaminates piped output."""
    sys.stderr.write(f"gitnews: {message}\n")


# --------------------------------------------------------------------------------------
# shared pieces
# --------------------------------------------------------------------------------------


def banner(data_status: str) -> str:
    """The synthetic-data banner, or ``""`` for a live ledger.

    Two lines rather than one: a single line scrolls past, and this is the label that stops
    a reader quoting an invented earthquake as a real one.
    """
    if data_status != "fixture":
        return ""
    return _style(
        f"!! {FIXTURE_MARKER} — this ledger publishes data_status: fixture.\n"
        f"!! Every event, organisation, publisher, person and place in it is invented.\n"
        f"!! It is not news. See STATUS.md.\n",
        "bold red",
    )


def _num(value: float) -> str:
    """A score as the ledger prints it: three decimals, trailing zeros stripped.

    Matches the human feed (``latest.md``) exactly, so a number read here and the same number
    read there are the same string and nobody has to wonder whether 0.600 and 0.6 differ
    (docs/DATA_MODEL.md §19).
    """
    text = f"{value:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _clock(timestamp: str) -> str:
    """``HH:MM UTC`` -- the form the published human feed uses."""
    return f"{timestamp[11:16]} UTC"


def _status(value: str) -> str:
    return _style(value, _STATUS_STYLE.get(value, ""))


def _symbol(value: str) -> str:
    return _style(value or " ", _SYMBOL_STYLE.get(value, ""))


def _header(text: str) -> str:
    return _style(text, "bold")


def _dim(text: str) -> str:
    return _style(text, "dim")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _empty(what: str) -> str:
    return _dim(f"(no {what})")


def _filters_line(payload: Mapping[str, Any]) -> list[str]:
    """Echo back the filters that produced this result, or nothing when there were none.

    A reader looking at two results has no other way to tell an empty feed from an
    over-narrow filter, and that ambiguity is the one thing a news tool must never leave open.
    """
    filters = payload.get("filters") or {}
    active: list[str] = []
    for key, value in sorted(filters.items()):
        if value in (None, [], (), ""):
            continue
        # Repeated options arrive as lists; rendered as `topic=a+b` rather than with Python's
        # list repr, which would put quotes and brackets in front of a reader who never typed
        # either.
        rendered = "+".join(str(v) for v in value) if isinstance(value, (list, tuple)) else value
        active.append(f"{key.replace('_', '-')}={rendered}")
    return [_dim(f"Filters: {', '.join(active)}")] if active else []


def _summary_lines(summary: Mapping[str, Any], *, position: int | None = None) -> list[str]:
    """The three-line block one event occupies in a list.

    Headline, then the numbers a reader decides on, then the identifiers they would act on.
    Ordered that way because scanning stops at the first line that answers the question.
    """
    prefix = f"{position}. " if position is not None else ""
    facets = ", ".join(str(t) for t in summary.get("topics", ())) or "-"
    places = ", ".join(str(loc) for loc in summary.get("locations", ())) or "-"
    change = summary.get("last_change_type") or "-"
    sources = _count(int(summary.get("independent_source_count", 0)), "independent source")
    identity = (
        f"{summary['id']} · v{summary['version']} · {change} · {facets} · {places}"
    )
    return [
        f"{prefix}{_header(_esc(summary['headline']))}",
        f"{_INDENT}{_status(str(summary['status']))} · importance "
        f"{_num(float(summary['importance']))} · confidence "
        f"{_num(float(summary['confidence']))} · {sources} · "
        f"updated {_clock(str(summary['last_updated']))}",
        f"{_INDENT}{_dim(identity)}",
        f"{_INDENT}{_dim(str(summary['path']))}",
    ]


# --------------------------------------------------------------------------------------
# per-command renderers
# --------------------------------------------------------------------------------------


def render_latest(payload: Mapping[str, Any]) -> str:
    """``gitnews latest`` -- the active feed, in published order."""
    events: Sequence[Mapping[str, Any]] = payload.get("events", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    out.append(
        _header(f"Latest — {_count(len(events), 'event')}")
        + _dim(
            f"  generated {payload.get('generated_at', '?')} · build "
            f"{payload.get('build_id', '?')}"
        )
    )
    window = payload.get("window") or {}
    if window:
        out.append(
            _dim(
                f"Active window: {window.get('recent_hours')}h, extended to "
                f"{window.get('extended_days')}d for "
                f"{', '.join(window.get('extended_statuses', ())) or 'nothing'}"
            )
        )
    out.extend(_filters_line(payload))
    out.append("")
    if not events:
        out.append(_empty("events match"))
        return "\n".join(out)
    for position, summary in enumerate(events, start=1):
        out.extend(_summary_lines(summary, position=position))
        out.append("")
    return "\n".join(out).rstrip("\n")


def render_diff(payload: Mapping[str, Any]) -> str:
    """``gitnews diff`` -- what a batch, or a span of batches, reported.

    The commit-symbol tally is printed last and spelled out. It is the same projection the
    commit subject uses (``+14 ~9 !2 -1``, BUILD_PLAN 2.5), and a consumer meeting it for the
    first time in ``git log`` should be able to learn it from here.
    """
    changes: Sequence[Mapping[str, Any]] = payload.get("changes", ())
    updates: Sequence[Mapping[str, Any]] = payload.get("updates", ())
    span = payload.get("range") or {}

    out: list[str] = [banner(str(payload.get("data_status", "")))]
    out.append(
        _header(f"Diff — {_count(len(changes), 'change')} in {_count(len(updates), 'update')}")
    )
    out.append(_dim(_describe_range(span)))
    out.extend(_filters_line(payload))
    out.append("")

    if not changes:
        out.append(_empty("changes match"))
        return "\n".join(out)

    width = max(len(str(c["change_type"])) for c in changes)
    for change in changes:
        headline = change.get("headline")
        out.append(
            f"{_symbol(str(change.get('symbol', '')))} "
            f"{str(change['change_type']).ljust(width)}  "
            f"{change['event_id']}  "
            f"{_header(_esc(headline)) if headline else _dim('(event file not in this clone)')}"
        )
        detail = [str(change["published_at"])]
        if change.get("status"):
            detail.append(_status(str(change["status"])))
        if change.get("importance") is not None:
            detail.append(f"importance {_num(float(change['importance']))}")
        if change.get("topics"):
            detail.append(", ".join(str(t) for t in change["topics"]))
        # Aligned under the event id: one symbol, a space, the padded change type, two spaces.
        out.append(f"{' ' * (width + 4)}{_dim(' · '.join(detail))}")
    out.append("")

    counts = payload.get("symbols") or {}
    tally = "  ".join(f"{_symbol(s)}{counts.get(s, 0)}" for s in SYMBOL_ORDER)
    out.append(f"{tally}   {_dim('+ added · ~ material · ! corrected/retracted · - left window')}")
    return "\n".join(out)


def _describe_range(span: Mapping[str, Any]) -> str:
    if span.get("commits"):
        return f"Commit range {span['commits']}"
    if span.get("update_id"):
        return f"Latest batch {span['update_id']} published {span.get('to', '?')}"
    return f"{span.get('from', '?')} .. {span.get('to', '?')}"


def render_event(event: Mapping[str, Any], path: str) -> str:
    """``gitnews event`` -- one full record, claims and sources included.

    Claims lead and sources follow, because the claims are the assertions and the sources are
    the evidence for them; a reader deciding whether to believe the event reads in that order
    (README, "Provenance over authority").
    """
    out: list[str] = [banner(str(event.get("data_status", "")))]
    out.append(_header(_esc(event["headline"])))
    out.append("")
    out.append(
        f"{_status(str(event['status']))} · importance "
        f"{_num(float(event.get('importance', 0.0)))} · confidence "
        f"{_num(float(event.get('confidence', 0.0)))} · v{event.get('version', '?')}"
    )
    out.append(
        _dim(
            f"{event['id']} · first seen {event['first_seen']} · updated "
            f"{event['last_updated']} · {path}"
        )
    )
    if event.get("last_change_type"):
        out.append(_dim(f"Last change: {event['last_change_type']}"))
    out.append("")
    out.append(_esc(event["summary"]))
    out.append("")

    out.append(_header("Facets"))
    out.append(f"{_INDENT}topics     {', '.join(str(t) for t in event.get('topics', ())) or '-'}")
    out.append(f"{_INDENT}locations  {', '.join(str(v) for v in event.get('locations', ())) or '-'}")
    entities = event.get("entities") or ()
    out.append(
        f"{_INDENT}entities   "
        + (", ".join(f"{_esc(e['name'])} ({e['type']})" for e in entities) or "-")
    )
    out.append(
        f"{_INDENT}sources    "
        f"{len(event.get('sources', ()))} document(s), "
        f"{event.get('independent_source_count', 0)} independent group(s)"
    )
    out.append("")

    claims = event.get("claims") or ()
    out.append(_header(f"Claims ({len(claims)})"))
    if not claims:
        out.append(f"{_INDENT}{_empty('claims')}")
    for claim in claims:
        core = "core" if claim.get("core") else "supporting"
        confidence = _num(float(claim.get("confidence", 0.0)))
        tally = _evidence_tally(claim.get("evidence", ()))
        detail = (
            f"{claim['id']} · {claim['status']} · {core} · "
            f"confidence {confidence} · {tally}"
        )
        out.append(f"{_INDENT}{_esc(claim['text'])}")
        out.append(f"{_INDENT}{_dim(detail)}")
    out.append("")

    sources = event.get("sources") or ()
    out.append(_header(f"Sources ({len(sources)})"))
    if not sources:
        out.append(f"{_INDENT}{_empty('sources')}")
    for source in sources:
        detail = (
            f"{_esc(source['publisher_name'])} · tier {source['reliability_tier']} · "
            f"{source['source_type']} · group {source['independence_group']} · "
            f"{source['published_at']}"
        )
        out.append(f"{_INDENT}{_esc(source['title'])}")
        out.append(f"{_INDENT}{_dim(detail)}")
        out.append(f"{_INDENT}{_dim(_esc(source['url']))}")

    if event.get("resolution_note"):
        out.append("")
        out.append(_header("Resolution"))
        out.append(f"{_INDENT}{_esc(event['resolution_note'])}")

    return "\n".join(out)


def _evidence_tally(evidence: Iterable[Mapping[str, Any]]) -> str:
    """``3 supporting, 1 contradicting`` -- the shape of a claim's evidence at a glance.

    Contradictions are counted separately rather than folded into a total because a claim
    with four sources of which one disagrees is a materially different object from one with
    three that agree, and the README promises that distinction is visible (line 401).
    """
    rows = list(evidence)
    supports = sum(1 for e in rows if e.get("stance") == "supports")
    contradicts = len(rows) - supports
    if not contradicts:
        return f"{supports} supporting"
    return f"{supports} supporting, {contradicts} contradicting"


def render_history(payload: Mapping[str, Any]) -> str:
    """``gitnews history`` -- one event's committed versions, oldest first."""
    versions: Sequence[Mapping[str, Any]] = payload.get("versions", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    out.append(
        _header(f"History — {_count(len(versions), 'version')}")
        + _dim(f"  {payload.get('event_id')} · {payload.get('path')}")
    )
    out.append("")
    if not versions:
        out.append(_empty("committed versions"))
        return "\n".join(out)
    for entry in versions:
        scores = (
            f"importance {_num(float(entry['importance']))} · "
            f"confidence {_num(float(entry['confidence']))} · "
            f"updated {entry['last_updated']}"
        )
        out.append(
            f"{_style(str(entry['commit'])[:12], 'cyan')}  {entry['committed_at']}  "
            f"v{entry['version']} · {_status(str(entry['status']))} · "
            f"{entry.get('last_change_type') or '-'}"
        )
        out.append(f"{_INDENT}{_esc(entry['headline'])}")
        out.append(f"{_INDENT}{_dim(scores)}")
        out.append(f"{_INDENT}{_dim(_esc(entry['subject']))}")
        out.append("")
    return "\n".join(out).rstrip("\n")


def render_search(payload: Mapping[str, Any]) -> str:
    """``gitnews search`` -- matching events, most important first."""
    results: Sequence[Mapping[str, Any]] = payload.get("results", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    query = payload.get("query")
    out.append(
        _header(f"Search — {_count(len(results), 'result')}")
        + _dim(f"  {'query ' + repr(query) if query else 'no query'}")
    )
    out.extend(_filters_line(payload))
    out.append("")
    if not results:
        out.append(_empty("events match"))
        return "\n".join(out)
    for position, result in enumerate(results, start=1):
        out.extend(_summary_lines(result, position=position))
        # Only when a text query produced the match. A result selected purely by --entity or
        # --topic matched no field in particular, and saying so would be noise.
        fields = [f for f in result.get("matched", ()) if f != "*"]
        if fields:
            out.append(f"{_INDENT}{_dim('matched in ' + ', '.join(fields))}")
        out.append("")
    return "\n".join(out).rstrip("\n")


def render_corrections(payload: Mapping[str, Any]) -> str:
    """``gitnews corrections`` -- the correction stream, oldest first.

    Oldest first because corrections accumulate and the file they come from is append-only:
    reading them in publication order is reading them in the order the record was repaired.
    """
    rows: Sequence[Mapping[str, Any]] = payload.get("corrections", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    out.append(_header(f"Corrections — {_count(len(rows), 'record')}"))
    out.extend(_filters_line(payload))
    out.append("")
    if not rows:
        out.append(_empty("corrections"))
        return "\n".join(out)
    for row in rows:
        out.append(
            f"{_style(str(row['correction_type']), 'red')}  {row['published_at']}  "
            f"{row['event_id']}"
            + (f" · {row['claim_id']}" if row.get("claim_id") else "")
        )
        out.append(f"{_INDENT}was:  {_esc(row['previous_value']) or _dim('(absent)')}")
        out.append(f"{_INDENT}now:  {_esc(row['corrected_value']) or _dim('(withdrawn)')}")
        out.append(f"{_INDENT}why:  {_esc(row['reason'])}")
        for url in row.get("evidence_urls", ()):
            out.append(f"{_INDENT}      {_dim(_esc(url))}")
        out.append("")
    return "\n".join(out).rstrip("\n")


def render_sources(payload: Mapping[str, Any]) -> str:
    """``gitnews sources`` -- the publisher registry.

    Tier and independence group are shown for every publisher because they are the two fields
    that decide whether a second report counts as confirmation (BUILD_PLAN 2.7), and a reader
    auditing a confidence score needs them in front of them.
    """
    publishers: Sequence[Mapping[str, Any]] = payload.get("publishers", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    out.append(
        _header(f"Sources — {_count(len(publishers), 'publisher')}")
        + _dim(f"  generated {payload.get('generated_at', '?')}")
    )
    out.append("")
    if not publishers:
        out.append(_empty("publishers"))
        return "\n".join(out)
    width = max(len(str(p["name"])) for p in publishers)
    for publisher in publishers:
        detail = (
            f"{publisher['id']} · group {publisher.get('independence_group', '-')} · "
            f"owner {publisher.get('ownership_group', '-')} · "
            f"{_esc(publisher.get('homepage', '-'))}"
        )
        out.append(
            f"{_header(_esc(str(publisher['name']).ljust(width)))}  "
            f"tier {publisher.get('reliability_tier', '?')}  "
            f"{_dim(str(publisher.get('country', '??')))}  "
            f"{_dim(str(publisher.get('access_method', '?')))}"
        )
        out.append(f"{_INDENT}{_dim(detail)}")
    return "\n".join(out)


def render_validation(payload: Mapping[str, Any]) -> str:
    """``gitnews validate`` -- the publication gate, run from the consumer's side.

    Every failure is listed rather than only the first. A repository with a schema drift
    across forty event files should be diagnosable in one run (the same argument
    ``validate_artifacts`` makes on the publisher side).
    """
    failures: Sequence[Mapping[str, Any]] = payload.get("failures", ())
    out: list[str] = [banner(str(payload.get("data_status", "")))]
    checked = int(payload.get("artifacts", 0))
    records = int(payload.get("records", 0))

    if not checked:
        out.append(_style("No published artifacts found.", "yellow"))
        out.append(
            _dim(
                "This repository contains no latest.json, events/, updates/, rankings/, "
                "corrections/ or sources/registry.json, so there was nothing to validate."
            )
        )
        return "\n".join(out)

    out.append(
        _header(f"Validate — {_count(checked, 'artifact')}, {_count(records, 'record')}")
    )
    out.append("")
    if not failures:
        out.append(_style("OK — every artifact validates against the public schemas.", "green"))
        for check in payload.get("checks", ()):
            out.append(f"{_INDENT}{_dim('pass  ' + str(check))}")
        return "\n".join(out)

    out.append(_style(f"FAILED — {_count(len(failures), 'problem')}.", "bold red"))
    out.append("")
    for failure in failures:
        out.append(f"{_style('✗', 'red')} {failure['path']}  {_dim(str(failure['check']))}")
        for line in str(failure["message"]).splitlines():
            out.append(f"{_INDENT}{_esc(line)}")
    return "\n".join(out)

