"""Artifact renderers: pure functions from records to bytes.

Nothing here touches the filesystem, the clock, or Git. Every function takes a
:class:`~gitnews.publisher.context.BuildContext` and returns the exact text that will be
written, which is what makes the determinism test a two-line assertion: render twice,
compare strings. A renderer that wrote its own file would have to be tested by reading the
file back, and the read would hide an encoding bug that the comparison catches.

Four rules run through all of it.

**Every array is sorted by a declared total order** (docs/DATA_MODEL.md §20). The feed
orders sort by relevance because they are regenerated wholesale; durable records sort by
``id`` ascending so that a changed confidence score does not reorder an array and turn a
one-line diff into a rewritten block. Where the declared key can tie -- evidence edges, and
any array whose ids a non-validating store could duplicate -- ``canonical_json`` of the
element closes it, because a stable sort that ties falls through to insertion order and
insertion order is the input sequence BUILD_PLAN 2.3 forbids from reaching output.

**Source-derived text is escaped for the context it lands in.** Every headline, summary and
name in this system came out of a document GIT News did not write, and Markdown is a
markup language: unescaped, a headline can open a heading, embed a remote image, inject raw
HTML, or forge the synthetic-data banner that BUILD_PLAN 2.10 relies on. See
:func:`md_inline`, :func:`md_block` and :func:`md_link_dest`.

**Time-dependent values exist only in views.** ``freshness`` and ``rank_score`` are computed
here, at render time, from ``ctx.build_time``, and are written only into ``rankings/*.json``
and the feed ordering -- never onto an event (ADR-0006).

**Fixture data announces itself.** When ``ctx.data_status == "fixture"`` every Markdown
artifact opens with a banner and every JSON artifact carries the field. This repository is
public, and synthetic events that read like news must never be mistakable for news
(BUILD_PLAN 2.10).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Final

from gitnews.core import (
    canonical_json,
    canonical_jsonl,
    clamp,
    hours_between,
    parse_ts,
    score,
    shift,
    sorted_records,
    to_epoch_ms,
)

from gitnews.publisher.context import BuildContext

__all__ = [
    "ACTIVE_WINDOW",
    "EVENT_SUMMARY_FIELDS",
    "FRESHNESS_HALF_LIFE_HOURS",
    "RANK_FRESHNESS_FLOOR",
    "ActiveWindow",
    "RankingPlan",
    "event_path",
    "event_summary",
    "feed_order",
    "freshness_at",
    "md_block",
    "md_inline",
    "md_link_dest",
    "normalize_event",
    "rank_score_for",
    "scrub_record",
    "scrub_text",
    "render_corrections",
    "render_digest",
    "render_event_file",
    "render_latest_json",
    "render_latest_jsonl",
    "render_latest_md",
    "render_rankings",
    "render_source_registry",
    "select_active",
    "synthetic_banner",
]

#: ``freshness = 2^(-age_hours / 36)`` (BUILD_PLAN 2.8). A 36-hour half-life: a full news
#: cycle before a story loses half its recency weight.
FRESHNESS_HALF_LIFE_HOURS: Final = 36.0

#: ``rank_score = importance * (0.6 + 0.4 * freshness)``. The floor means freshness can
#: depress a score by at most 40%, so a day-old major event still outranks a brand-new
#: trivial one -- which is the whole difference between this and a reverse-chronological list.
RANK_FRESHNESS_FLOOR: Final = 0.6

#: The same two constants in exact form. ``rank_score`` is computed in ``Decimal`` so that
#: this module and :mod:`gitnews.ranking.score` produce the identical number for identical
#: published inputs; see :func:`rank_score_for`.
_RANK_FLOOR_EXACT: Final = Decimal("0.6")
_RANK_SPAN_EXACT: Final = Decimal("0.4")

#: The fourteen fields of an EventSummary (BUILD_PLAN 2.9, latest.schema.json).
EVENT_SUMMARY_FIELDS: Final = (
    "confidence",
    "first_seen",
    "headline",
    "id",
    "importance",
    "independent_source_count",
    "last_change_type",
    "last_updated",
    "locations",
    "path",
    "status",
    "summary",
    "topics",
    "version",
)

_STATUSES: Final = (
    "signal",
    "developing",
    "confirmed",
    "disputed",
    "resolved",
    "retracted",
    "dismissed",
)

_TOPICS: Final = (
    "business",
    "climate",
    "health",
    "politics",
    "science",
    "security",
    "technology",
    "world",
)

#: Month names spelled out rather than obtained from ``strftime("%B")``: ``%B`` is
#: locale-dependent, and a build under a French locale would emit different bytes for
#: identical input (BUILD_PLAN 2.3).
_MONTH_NAMES: Final = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

#: Relative depth from ``events/YYYY/MM/DD/HH/`` back to the repository root.
_EVENT_SCHEMA_POINTER: Final = "../../../../../schema/event.schema.json"

#: Relative prefix from ``digests/daily/<file>.md`` back to the repository root.
#:
#: Every path a renderer computes -- ``event_summary()["path"]``, the banner's ``STATUS.md``
#: -- is repository-root-relative, which is correct in ``latest.md`` and wrong in every
#: artifact below the root. Without this, a digest's links resolve against
#: ``digests/daily/`` and all of them 404. Markdown has no way to express "from the
#: repository root", so the prefix has to be carried explicitly.
DIGEST_TO_ROOT: Final = "../../"


# --------------------------------------------------------------------------------------
# active window
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ActiveWindow:
    """The membership rule for ``latest.*`` (BUILD_PLAN 2.9, DATA_MODEL §16.5).

    Thresholds are values rather than module constants because a self-hosted deployment
    legitimately runs a different window (README line 753), and because publishing the rule
    beside its result is what lets a consumer tell an empty feed from a narrow one.

    The extension for unsettled statuses is not a convenience. Dropping a disputed story out
    of the feed after three days would quietly resolve it by omission, and a slow-moving
    disputed event is exactly the thing a reader most needs to still be able to see.
    """

    recent_hours: int = 72
    extended_days: int = 14
    extended_statuses: tuple[str, ...] = ("developing", "disputed")

    def bounds(self, build_time: str) -> tuple[str, str]:
        """``(from, to)`` -- ``from`` is the widest boundary any event could satisfy."""
        return shift(build_time, days=-self.extended_days), build_time

    def contains(self, event: Mapping[str, Any], build_time: str) -> bool:
        age_hours = hours_between(str(event["last_updated"]), build_time)
        if age_hours <= self.recent_hours:
            return True
        return (
            event.get("status") in self.extended_statuses
            and age_hours <= self.extended_days * 24
        )

    def record(self, build_time: str) -> dict[str, Any]:
        """The ``window`` block published inside ``latest.json``."""
        start, end = self.bounds(build_time)
        return {
            "extended_days": self.extended_days,
            # Sorted as declared in EventStatus, not alphabetically: the enum's order is
            # the lifecycle's order, and reproducing it keeps the two readable together.
            "extended_statuses": [s for s in _STATUSES if s in self.extended_statuses],
            "from": start,
            "recent_hours": self.recent_hours,
            "to": end,
        }


#: The published GIT News policy: 72 hours, extended to 14 days for unsettled events.
ACTIVE_WINDOW: Final = ActiveWindow()


def select_active(
    events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    window: ActiveWindow = ACTIVE_WINDOW,
) -> list[dict[str, Any]]:
    """The events in the active window, in feed order."""
    # Scrubbed here because every view -- latest.*, the digest, all nine rankings -- is
    # rendered from this list, so one call covers them all. Event files are scrubbed
    # separately in normalize_event; between the two, nothing the publisher writes
    # carries an invisible or control character (guide 24).
    inside = [scrub_record(dict(e)) for e in events if window.contains(e, ctx.build_time)]
    return feed_order(inside, ctx)


# --------------------------------------------------------------------------------------
# time-dependent scoring (views only)
# --------------------------------------------------------------------------------------


def freshness_at(last_updated: str, build_time: str) -> float:
    """``2^(-age_hours / 36)``, quantized.

    Negative ages -- an event whose ``last_updated`` sits after the build time, which is a
    data error rather than a physical possibility -- are clamped to 1.0 rather than allowed
    to exceed it, because ``freshness`` is declared on [0, 1] and a score outside its own
    range fails the publication gate at a point far from the cause.
    """
    age_hours = hours_between(last_updated, build_time)
    if age_hours <= 0:
        return 1.0
    return clamp(2.0 ** (-age_hours / FRESHNESS_HALF_LIFE_HOURS))


def rank_score_for(importance: float, freshness: float) -> float:
    """``clamp(importance * (0.6 + 0.4 * freshness), 0, 1)``.

    Computed from the *quantized* freshness, not from full float precision, so that a
    consumer recomputing ``rank_score`` from the numbers printed in the ranking file gets
    the number printed in the ranking file (DATA_MODEL §19).

    In exact decimal arithmetic, matching :func:`gitnews.ranking.score.rank_score` term for
    term. Two implementations of one published formula are allowed to exist -- the layering
    keeps the publisher from importing ranking -- but they are not allowed to disagree, and
    in IEEE-754 they did: ``0.005 * (0.6 + 0.4 * 0.25)`` lands a hair under the exact 0.0035
    and rounds half-to-even down to 0.003, while the decimal computation rounds the exact
    tie up to 0.004. Eleven such pairs exist below importance 0.05 alone. The consequence is
    not a cosmetic third decimal: ``rank_score`` is the primary feed sort key, so a
    disagreement reorders ``latest.json`` against ``rankings/global.json``.
    """
    multiplier = _RANK_FLOOR_EXACT + _RANK_SPAN_EXACT * Decimal(str(freshness))
    return clamp(Decimal(str(importance)) * multiplier)  # type: ignore[arg-type]


def _rank_score_of(event: Mapping[str, Any], build_time: str) -> float:
    return rank_score_for(
        score(event.get("importance", 0.0)),
        freshness_at(str(event["last_updated"]), build_time),
    )


def feed_order(
    events: Iterable[Mapping[str, Any]], ctx: BuildContext
) -> list[dict[str, Any]]:
    """Sort by ``rank_score`` desc, ``last_updated`` desc, ``id`` asc.

    A total order -- no two events can tie on all three, because ``id`` is unique. Total
    rather than merely deterministic: a partial order would let the input sequence leak into
    the output whenever two events matched on score and time, which is exactly the case a
    high-volume batch produces most often.
    """
    return sorted_records(
        (dict(e) for e in events),
        key=lambda e: (
            -_rank_score_of(e, ctx.build_time),
            -to_epoch_ms(str(e["last_updated"])),
            str(e["id"]),
        ),
    )


# --------------------------------------------------------------------------------------
# paths and projections
# --------------------------------------------------------------------------------------


def event_path(event: Mapping[str, Any]) -> str:
    """Repository-relative path of an event file, partitioned by ``first_seen``.

    By ``first_seen`` and never by ``last_updated``, so the file is written once and never
    moves (guide §17.2). A moved file appears in a diff as a delete plus an add --
    indistinguishable from a retraction followed by a new event -- which would corrupt
    exactly the signal this product exists to carry.
    """
    moment = parse_ts(str(event["first_seen"]))
    return (
        f"events/{moment.year:04d}/{moment.month:02d}/{moment.day:02d}/"
        f"{moment.hour:02d}/{event['id']}.json"
    )


def event_summary(event: Mapping[str, Any]) -> dict[str, Any]:
    """Project an event onto the fourteen-field EventSummary (BUILD_PLAN 2.9).

    ``last_change_type`` is required in the summary though optional on the event: every
    event in the feed arrived through some transition, and a consumer filtering the feed by
    change type must not have to treat a missing key as a category of its own. Falling back
    to ``"modified"`` is the conservative reading -- it claims material change without
    claiming which kind.
    """
    return {
        "confidence": score(event.get("confidence", 0.0)),
        "first_seen": event["first_seen"],
        "headline": event["headline"],
        "id": event["id"],
        "importance": score(event.get("importance", 0.0)),
        "independent_source_count": int(event.get("independent_source_count", 0)),
        "last_change_type": event.get("last_change_type", "modified"),
        "last_updated": event["last_updated"],
        "locations": sorted_records(event.get("locations", ()), key=str),
        "path": event_path(event),
        "status": event["status"],
        "summary": event["summary"],
        "topics": sorted_records(event.get("topics", ()), key=str),
        "version": int(event["version"]),
    }


# --------------------------------------------------------------------------------------
# event files
# --------------------------------------------------------------------------------------


def scrub_text(value: str) -> str:
    """Remove invisible and control characters from source-derived text (guide §24).

    Two categories, for one reason each.

    ``Cf`` -- bidi overrides (``U+202E``), isolates (``U+2066``-``U+2069``), zero-width
    spaces, soft hyphens, ``U+FEFF``. These carry no information in a headline and are a
    pure spoofing surface: ``U+202E`` visually reverses the text after it, so a headline can
    render as the opposite of what it says, and a zero-width space hides a word boundary
    from a human while every parser still sees it. A ledger whose entire product is that a
    human and a machine read the same record cannot publish characters that make them read
    different ones.

    ``Cc`` -- control characters, except ``\\n`` and ``\\t``, which are legitimate in a
    multi-line summary. The rest terminate lines, ring bells, and reposition cursors in a
    terminal, and ``cat latest.md`` is a documented way to read this feed (README line 88).

    Removal, not rejection. One hostile feed title must not be able to halt publication of
    the whole ledger, and these characters are never editorially meaningful, so dropping
    them changes nothing a reader wanted. It is deterministic, so the byte-identical rebuild
    gate is unaffected.
    """
    return "".join(
        ch
        for ch in value
        if not (
            unicodedata.category(ch) == "Cf"
            or (unicodedata.category(ch) == "Cc" and ch not in "\n\t")
        )
    )


def scrub_record(value: Any) -> Any:
    """Apply :func:`scrub_text` to every string anywhere in a record.

    Recursive and total rather than applied field by field. A per-field list is a list
    somebody has to remember to extend, and the field it will not be extended for is the
    next one that starts carrying source-derived text.
    """
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, Mapping):
        return {k: scrub_record(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub_record(v) for v in value]
    return value


# --------------------------------------------------------------------------------------
# Markdown escaping
# --------------------------------------------------------------------------------------
#
# Every string a renderer interpolates into a ``.md`` artifact that did not originate in
# this module originated in a document GIT News did not write. ``scrub_text`` removes the
# characters that make a human and a machine read different records; it does not remove the
# characters that make a *renderer* read markup. Those are different problems and they need
# different answers: a headline containing ``<img onerror=...>`` is not invisible, it is
# structural, and left alone it becomes part of the published document.
#
# The danger is not only XSS. BUILD_PLAN 2.10 makes the synthetic-data banner the control
# that keeps this corpus from being mistaken for news, and the banner is a blockquote
# containing a heading -- which is to say, it is Markdown that a headline could forge.
# Escaping is what keeps the banner a statement by the publisher rather than a shape any
# source-derived string can draw.


#: Characters that are active Markdown or HTML *anywhere in a line*.
#:
#: ``<`` and ``>`` are the whole HTML surface: ``<script>``, ``<img onerror=...>``, and the
#: autolink form ``<javascript:...>``. ``` ` ``` opens a code span or, tripled, a fence.
#: ``[`` and ``]`` open a link and -- after a ``!`` -- an image, so escaping them is what
#: stops a remote tracking pixel and a ``javascript:`` destination. ``*`` opens emphasis,
#: which matters past cosmetics: :func:`_indicators` publishes ``**RETRACTED**`` and
#: ``**DISPUTED**`` as bold runs on the same digest line as the headline, so unescaped
#: emphasis lets a headline forge a retraction marker. ``|`` delimits a table cell, ``~``
#: opens strikethrough, and a trailing ``#`` closes an ATX heading. ``\`` is escaped first,
#: or every other escape would be re-escaped.
#:
#: Deliberately absent: ``(``, ``)``, ``!`` and ``.``. A paren is only active immediately
#: after a ``]`` and a ``!`` only immediately before a ``[``, both of which are escaped, so
#: neither can form markup -- and leaving them alone keeps ``(XB)`` readable in a file the
#: README tells people to ``cat``. ``&`` is absent because CommonMark resolves an entity to
#: a literal character in *text* rather than to markup, and the ``<`` an exploit would need
#: is escaped.
_MD_ACTIVE: Final = "\\`*[]<>|~#"

#: Active only at the start of a line, where they open a block: bullet list, thematic
#: break, setext underline. Checked at line start only, so a hyphen inside a sentence stays
#: a hyphen. ``#`` and ``>`` need no entry here -- they are in :data:`_MD_ACTIVE` already.
_MD_BLOCK_STARTERS: Final = "-+="

#: Characters that terminate or nest a Markdown link destination, percent-encoded rather
#: than backslash-escaped because a destination is a URL and percent-encoding is the
#: encoding a URL already has.
_MD_DEST_UNSAFE: Final = ' "<>()`\\\''

#: Schemes that must never become live in a published link. Neutralised by encoding the
#: colon, which turns the destination into an inert relative path rather than dropping it
#: silently -- a reader can still see what was there.
_MD_SAFE_SCHEMES: Final = ("http", "https")


def _escapes_underscore(text: str, index: int) -> bool:
    """Whether the ``_`` at ``index`` can open or close emphasis.

    CommonMark treats an intraword underscore as literal -- ``foo_bar_baz`` is text, not
    emphasis -- and every id this repository publishes (``evt_``, ``src_``, ``clm_``) is
    exactly that shape. Escaping unconditionally would backslash every id in every digest to
    defend against a construction the specification already refuses to parse.
    """
    before = text[index - 1] if index > 0 else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    return not (before.isalnum() and after.isalnum())


def _escape_active(text: str) -> str:
    return "".join(
        "\\" + ch
        if ch in _MD_ACTIVE or (ch == "_" and _escapes_underscore(text, i))
        else ch
        for i, ch in enumerate(text)
    )


def md_inline(value: Any) -> str:
    """Escape source-derived text for interpolation *inside* a Markdown line.

    Whitespace is collapsed to single spaces before anything else, and that is the load
    bearing step. ``scrub_text`` deliberately preserves ``\\n`` for multi-line summaries, so
    without collapsing, a headline carrying ``"\\n\\n# Latest\\n\\n## 1. "`` closes the
    heading it was interpolated into and opens a second document -- forging the feed's own
    top story inside the real one. A headline, a title, an entity name and a publisher name
    are single-line by definition, so nothing is lost.
    """
    return _escape_active(" ".join(scrub_text(str(value)).split()))


def md_block(value: Any) -> str:
    """Escape source-derived text that occupies whole lines of its own -- a summary.

    Line structure is preserved because a summary is legitimately multi-line, which means
    every line is a line *start* and every block-opening marker is reachable: a leading
    ``#`` is a heading, a leading ``-`` a list, a leading ``>`` a blockquote of the shape
    the synthetic-data banner uses. Each line is escaped as inline text and then guarded at
    its first character.

    Leading indentation is dropped rather than escaped: four spaces open an indented code
    block, and indentation carries no editorial meaning in a summary. Runs of blank lines
    collapse to one, so the paragraph structure a source supplies survives and an attempt to
    push content down the page does not.
    """
    lines: list[str] = []
    for raw in scrub_text(str(value)).split("\n"):
        line = _escape_active(" ".join(raw.split()))
        if line and (line[0] in _MD_BLOCK_STARTERS or _opens_ordered_list(line)):
            line = "\\" + line
        lines.append(line)
    text = "\n".join(lines)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip("\n")


def _opens_ordered_list(line: str) -> bool:
    """``1.`` or ``1)`` at line start -- an ordered list marker (CommonMark: 1-9 digits)."""
    digits = 0
    while digits < len(line) and line[digits].isdigit():
        digits += 1
    return 1 <= digits <= 9 and line[digits : digits + 1] in (".", ")")


def md_link_dest(value: Any) -> str:
    """Encode a link destination so it cannot terminate, nest, or activate.

    Every destination this module writes is a repository-relative path it computed itself,
    so in practice this changes nothing -- which is the point of putting it in: the day a
    path is derived from a field with a wider character set, a space or a ``)`` in it closes
    the destination early and the remainder lands in the document as text.

    A non-``http(s)`` scheme has its colon encoded rather than being dropped. ``javascript``
    stops being a scheme and the destination becomes an inert relative path, so the link
    survives as something a reader can see and inspect instead of vanishing silently.
    """
    text = scrub_text(str(value))
    encoded = "".join(
        "".join(f"%{byte:02X}" for byte in ch.encode("utf-8"))
        if ch in _MD_DEST_UNSAFE or ord(ch) < 0x20 or ord(ch) == 0x7F
        else ch
        for ch in text
    )
    head, colon, rest = encoded.partition(":")
    if colon and "/" not in head and head.lower() not in _MD_SAFE_SCHEMES:
        return f"{head}%3A{rest}"
    return encoded


def normalize_event(event: Mapping[str, Any]) -> dict[str, Any]:
    """Impose every declared array order and score quantization, without stamping anything.

    The publisher is the last gate before the public record, so it re-imposes ordering here
    rather than trusting upstream to have kept it (DATA_MODEL §20). An upstream that sorted
    correctly loses nothing; an upstream that regressed still produces a stable diff.

    Split out from :func:`render_event_file` because change classification has to compare
    like with like. The previous state is read back from a *rendered* file; the current state
    comes straight from the store. Comparing those two directly would report an event as
    ``modified`` on every build forever purely because the store happened to hold its
    ``entities[]`` in a different order -- a permanent false positive in the one signal the
    product sells.
    """
    record = scrub_record(dict(event))

    record["importance"] = score(record.get("importance", 0.0))
    record["confidence"] = score(record.get("confidence", 0.0))

    record["topics"] = sorted_records(record.get("topics", ()), key=str)
    record["locations"] = sorted_records(record.get("locations", ()), key=str)
    record["entities"] = sorted_records(
        (dict(e) for e in record.get("entities", ())),
        key=lambda e: (str(e["id"]), canonical_json(e)),
    )
    record["sources"] = sorted_records(
        (dict(s) for s in record.get("sources", ())),
        key=lambda s: (str(s["id"]), canonical_json(s)),
    )
    record["claims"] = sorted_records(
        # `_ordered_claim` has already imposed the evidence order, so the tiebreaker is
        # computed over a claim that is itself already canonical -- two claims that differ
        # only in the input order of their evidence produce the same key, as they must.
        (_ordered_claim(c) for c in record.get("claims", ())),
        key=lambda c: (str(c["id"]), canonical_json(c)),
    )
    for key in ("merged_from", "split_into"):
        if key in record:
            record[key] = sorted_records(record[key], key=str)

    if "ranking_hints" in record:
        record["ranking_hints"] = {
            k: score(v) for k, v in sorted(dict(record["ranking_hints"]).items())
        }

    return record


def render_event_file(
    event: Mapping[str, Any],
    ctx: BuildContext,
    *,
    change_type: str | None = None,
) -> str:
    """Canonical JSON for one event file.

    ``published_at`` and ``provenance`` are stamped from ``ctx`` because they describe *this*
    build. That is also why an unchanged event is never re-rendered: re-stamping would rewrite
    every file on every batch and destroy the diff (ADR-0006's argument, applied to
    provenance).
    """
    record = normalize_event(event)

    record["$schema"] = _EVENT_SCHEMA_POINTER
    record["schema_version"] = ctx.schema_version
    record["data_status"] = ctx.data_status
    record["published_at"] = ctx.build_time
    record["provenance"] = ctx.provenance(record.get("provenance"))
    if change_type is not None:
        record["last_change_type"] = change_type

    return canonical_json(record)


def _ordered_claim(claim: Mapping[str, Any]) -> dict[str, Any]:
    """A claim with its evidence in declared order: ``source_id`` asc, then ``stance`` asc.

    ``canonical_json`` closes the order. ``(source_id, stance)`` is not total: two evidence
    edges from one source with one stance and different ``span_hash`` values are legal --
    ``claim.schema.json`` requires only those two fields, and its ``uniqueItems`` compares
    whole objects, so a pair that ties on the sort key and differs elsewhere validates. A
    stable sort then falls through to insertion order, which is exactly the input sequence
    BUILD_PLAN 2.3 forbids from reaching output and which ``docs/DATA_MODEL.md`` states is
    impossible. It was reachable: same event, evidence list reversed, both schema-valid,
    different published bytes.
    """
    record = dict(claim)
    record["confidence"] = score(record.get("confidence", 0.0))
    record["evidence"] = sorted_records(
        (dict(e) for e in record.get("evidence", ())),
        key=lambda e: (str(e["source_id"]), str(e["stance"]), canonical_json(e)),
    )
    return record


# --------------------------------------------------------------------------------------
# latest.*
# --------------------------------------------------------------------------------------


def _feed_counts(summaries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Status and topic breakdown, every key present even at zero.

    A shape that depended on content would turn a bucket becoming non-empty into an inserted
    line in the diff rather than a changed value -- the same argument that keeps all eleven
    manifest arrays present.
    """
    by_status = {s: 0 for s in _STATUSES}
    by_topic = {t: 0 for t in _TOPICS}
    for summary in summaries:
        status = str(summary["status"])
        if status in by_status:
            by_status[status] += 1
        for topic in summary["topics"]:
            if topic in by_topic:
                by_topic[str(topic)] += 1
    return {"by_status": by_status, "by_topic": by_topic, "events": len(summaries)}


def render_latest_json(
    events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    window: ActiveWindow = ACTIVE_WINDOW,
) -> str:
    """``latest.json`` -- the rolling active window, regenerated wholesale."""
    summaries = [event_summary(e) for e in feed_order(events, ctx)]
    return canonical_json(
        {
            "build_id": ctx.build_id,
            "counts": _feed_counts(summaries),
            "data_status": ctx.data_status,
            "events": summaries,
            "generated_at": ctx.build_time,
            "schema_version": ctx.schema_version,
            "window": window.record(ctx.build_time),
        }
    )


def render_latest_jsonl(events: Iterable[Mapping[str, Any]], ctx: BuildContext) -> str:
    """``latest.jsonl`` -- identical summaries in identical order, one per line.

    Same content and same order as ``latest.json`` by construction: both call
    :func:`feed_order` and :func:`event_summary`, so the two cannot drift into disagreeing
    about what the active feed is.
    """
    return canonical_jsonl(event_summary(e) for e in feed_order(events, ctx))


def synthetic_banner(ctx: BuildContext, *, root: str = "") -> str:
    """The banner every Markdown artifact opens with when the data is synthetic.

    Prominent by design, and machine-findable as well as human-readable: the HTML comment
    survives Markdown rendering, so a scraper that strips formatting still sees the label.
    A public repository containing well-formed synthetic news is a misinformation hazard the
    moment a single file is quoted out of context (BUILD_PLAN 2.10).

    ``root`` is the relative prefix from the artifact back to the repository root, so the
    ``STATUS.md`` link resolves from a nested file as well as from ``latest.md``. A banner
    whose one outbound link 404s is a banner readers learn to skip.
    """
    if not ctx.is_fixture:
        return ""
    return (
        "<!-- data_status: fixture -- SYNTHETIC DATA, NOT NEWS. "
        "Every entity below is invented. -->\n\n"
        "> ## SYNTHETIC DATA — THIS IS NOT NEWS\n"
        ">\n"
        "> Every event, organisation, publisher, person and place below is **invented**.\n"
        "> Country codes are ISO 3166-1 *user-assigned* codes (`XA`, `XB`, `XC`) and every\n"
        "> URL uses an RFC 2606 reserved domain, so nothing here can collide with, or be\n"
        "> read as a statement about, anything real.\n"
        ">\n"
        f"> `data_status: fixture` — see [STATUS.md]({root}STATUS.md).\n\n"
        "---\n\n"
    )


def _fmt_score(value: float) -> str:
    """Render a score exactly as the JSON artifacts render it.

    Trailing zeros stripped, so ``0.6`` reads as ``0.6`` in both places. A reader comparing
    ``latest.md`` against ``latest.json`` should never have to decide whether ``0.600`` and
    ``0.6`` are the same number.
    """
    text = f"{score(value):.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def _fmt_day(timestamp: str) -> str:
    moment = parse_ts(timestamp)
    return f"{moment.day} {_MONTH_NAMES[moment.month - 1]} {moment.year}"


def _fmt_clock(timestamp: str) -> str:
    return f"{timestamp[11:16]} UTC"


def _indicators(summary: Mapping[str, Any]) -> list[str]:
    """Correction, dispute and retraction markers for the human feed (guide §17.4).

    Derived from the record rather than passed in, so the marker cannot disagree with the
    data it labels.
    """
    marks: list[str] = []
    status = str(summary["status"])
    change = str(summary["last_change_type"])
    if status == "retracted" or change == "retracted":
        marks.append("**RETRACTED**")
    if change == "corrected":
        marks.append("**CORRECTED**")
    if status == "disputed":
        marks.append("**DISPUTED** — reliable sources materially disagree")
    return marks


def render_latest_md(
    events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    window: ActiveWindow = ACTIVE_WINDOW,
) -> str:
    """``latest.md`` -- the human rendering of the active feed (guide §17.4).

    Carries every field §17.4 requires: headline, status, confidence, importance, summary,
    independent source count, first seen, last updated, a link to the event JSON, a link to
    that file's history, and correction/dispute indicators.

    The history link is repository-relative in GitHub's ``../../commits/main/<path>`` form,
    matching the README's own commit links. Markdown has no way to express "the Git history
    of this file", and a link that only works after cloning would be useless in the place
    most readers meet the file.
    """
    summaries = [event_summary(e) for e in feed_order(events, ctx)]
    out: list[str] = [synthetic_banner(ctx)]
    out.append(f"# Latest — {_fmt_clock(ctx.build_time)}, {_fmt_day(ctx.build_time)}\n\n")

    if not summaries:
        out.append(
            "_No events are in the active window "
            f"({window.recent_hours}h, extended to {window.extended_days}d for unsettled "
            "events)._\n"
        )
        return _one_trailing_newline("".join(out))

    out.append(
        f"{len(summaries)} event(s) in the active window "
        f"({window.recent_hours}h, extended to {window.extended_days}d for unsettled "
        "events). Ordered by rank score.\n\n"
    )

    for position, summary in enumerate(summaries, start=1):
        path = str(summary["path"])
        if position > 1:
            out.append("---\n\n")
        out.append(f"## {position}. {md_inline(summary['headline'])}\n\n")
        marks = _indicators(summary)
        if marks:
            out.append("> " + " · ".join(marks) + "\n\n")
        out.append(
            f"**Status:** {md_inline(summary['status'])} · "
            f"**Importance:** {_fmt_score(float(summary['importance']))} · "
            f"**Confidence:** {_fmt_score(float(summary['confidence']))}\n\n"
        )
        out.append(f"{md_block(summary['summary'])}\n\n")
        out.append(
            f"Sources: {int(summary['independent_source_count'])} independent · "
            f"First seen: {_fmt_clock(str(summary['first_seen']))} · "
            f"Updated: {_fmt_clock(str(summary['last_updated']))} · "
            f"Version: {int(summary['version'])}\n\n"
        )
        out.append(
            f"[Event record]({md_link_dest(path)}) · "
            f"[History](../../commits/main/{md_link_dest(path)})\n\n"
        )

    return _one_trailing_newline("".join(out))


def _one_trailing_newline(text: str) -> str:
    """Exactly one ``\\n`` at the end, matching the canonical JSON rule.

    Markdown tolerates trailing blank lines and Git does not care, but a rule that held for
    every ``.json`` artifact and not for ``.md`` would be a rule with an exception nobody
    remembers -- and the golden tests assert exact bytes.
    """
    return text.rstrip("\n") + "\n"


# --------------------------------------------------------------------------------------
# rankings
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RankingPlan:
    """The ranking inputs one profile needs, supplied by the ranking layer.

    The publisher deliberately does not compute feature weights or per-feature
    contributions: those are ``gitnews.ranking``'s contract, and duplicating them here would
    give the repository two ranking implementations that could disagree while both passing
    their own tests. What the publisher *does* own is everything time-dependent --
    ``freshness``, ``rank_score`` and the resulting order -- because time enters this system
    only through :class:`BuildContext`.
    """

    weights: Mapping[str, float]
    components: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    #: Which events this profile ranks. ``None`` means every event handed to the renderer.
    #:
    #: Membership is a ranking decision, not a publication one: ``select_for_profile``
    #: excludes ``retracted`` and ``dismissed`` events and filters topic profiles by tag
    #: (RANKING.md §8). Without a way to state it, the publisher ranked the whole active
    #: window into all nine files, so a withdrawn story appeared in a feed whose entire
    #: purpose is what currently matters, and ``rankings/climate.json`` listed events with
    #: no climate tag.
    event_ids: tuple[str, ...] | None = None
    #: Importance under *this profile's* weights, per event id. Falls back to the value
    #: stored on the event.
    #:
    #: The event file stores one importance, computed under ``global``; there are nine
    #: weightings. A topic ranking that republished the stored number would publish
    #: ``weights`` and ``components`` that do not multiply out to the ``importance`` printed
    #: beside them -- and ``ranking.schema.json`` states that a consumer can recompute every
    #: ``rank_score`` in the file from the events alone.
    importances: Mapping[str, float] = field(default_factory=dict)

    def selects(self, event_id: str) -> bool:
        """Whether ``event_id`` belongs in this profile's ranking."""
        return self.event_ids is None or event_id in self.event_ids

    def importance_of(self, event: Mapping[str, Any]) -> float:
        """This profile's importance for ``event``, quantized."""
        return score(
            self.importances.get(str(event["id"]), event.get("importance", 0.0))
        )


def render_rankings(
    events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    *,
    profile: str,
    plan: RankingPlan,
) -> str:
    """``rankings/<profile>.json`` -- regenerated wholesale on every build.

    This is the one artifact family where churn is expected. Confining it here is what lets
    every event file stay byte-stable across builds (ADR-0006).

    ``rank`` is stored rather than left implicit in array position, so a single extracted
    entry -- a webhook body, a log line, an ``explain-rank`` output -- still states where it
    sat.

    Ordered by this profile's own ``rank_score``, not by the feed's. ``latest.*`` sorts on
    importance under ``global``; a topic file that borrowed that order would number its rows
    1..n in an order its own published scores contradict.
    """
    entries: list[dict[str, Any]] = []
    for event in events:
        event_id = str(event["id"])
        if not plan.selects(event_id):
            continue
        importance = plan.importance_of(event)
        fresh = freshness_at(str(event["last_updated"]), ctx.build_time)
        entries.append(
            {
                "components": {
                    key: score(value)
                    for key, value in sorted(dict(plan.components.get(event_id, {})).items())
                },
                "confidence": score(event.get("confidence", 0.0)),
                "event_id": event["id"],
                "freshness": fresh,
                "headline": event["headline"],
                "importance": importance,
                "path": event_path(event),
                "rank": 0,  # assigned after sorting
                "rank_score": rank_score_for(importance, fresh),
                # Sort input only, stripped below. last_updated is not a RankingEntry field:
                # it lives on the event, and duplicating it here would give one fact two homes.
                "_last_updated": str(event["last_updated"]),
            }
        )
    ordered = sorted_records(
        entries,
        key=lambda e: (
            -float(e["rank_score"]),
            -to_epoch_ms(str(e["_last_updated"])),
            str(e["event_id"]),
        ),
    )
    for position, entry in enumerate(ordered, start=1):
        entry["rank"] = position
        del entry["_last_updated"]
    entries = ordered

    return canonical_json(
        {
            "build_id": ctx.build_id,
            "data_status": ctx.data_status,
            "entries": entries,
            "generated_at": ctx.build_time,
            "profile": profile,
            "schema_version": ctx.schema_version,
            "weights": {k: score(v) for k, v in sorted(dict(plan.weights).items())},
        }
    )


# --------------------------------------------------------------------------------------
# corrections, registry, digests
# --------------------------------------------------------------------------------------


def render_corrections(
    records: Iterable[Mapping[str, Any]], ctx: BuildContext
) -> str:
    """``corrections/YYYY-MM.jsonl`` -- append-only, one record per line.

    Sorted by ``published_at`` ascending then ``id`` ascending (DATA_MODEL §20). Sorting
    rather than appending is what makes the file reproducible: two builds that learn the same
    corrections in different orders must still produce the same bytes, and a correction
    arriving out of order must not rewrite the lines below it.

    A correction is never edited. One that was itself wrong is superseded by a further
    correction, which is why deduplication here keeps the *first* record for an id rather
    than the last.
    """
    seen: dict[str, dict[str, Any]] = {}
    for record in records:
        row = dict(record)
        row.setdefault("schema_version", ctx.schema_version)
        row.setdefault("data_status", ctx.data_status)
        seen.setdefault(str(row["id"]), row)
    ordered = sorted_records(
        seen.values(), key=lambda r: (str(r["published_at"]), str(r["id"]))
    )
    return canonical_jsonl(ordered)


def render_source_registry(
    publishers: Iterable[Mapping[str, Any]], ctx: BuildContext
) -> str:
    """``sources/registry.json`` -- publishers sorted by ``id`` ascending.

    May be empty. A bootstrapping deployment with no approved sources is a legitimate state,
    and an empty registry represents it more honestly than an absent file.
    """
    return canonical_json(
        {
            "data_status": ctx.data_status,
            "generated_at": ctx.build_time,
            "publishers": sorted_records(
                (dict(p) for p in publishers),
                key=lambda p: (str(p["id"]), canonical_json(p)),
            ),
            "schema_version": ctx.schema_version,
        }
    )


def render_digest(
    events: Iterable[Mapping[str, Any]],
    ctx: BuildContext,
    *,
    date: str | None = None,
) -> str:
    """``digests/daily/YYYY-MM-DD.md`` -- what moved on one calendar day.

    Membership is by ``last_updated`` falling on ``date``, not by ``first_seen``: a digest
    answers "what changed today", and an event opened last week whose facts were corrected
    this morning belongs in today's digest. Ordering matches ``latest.md`` so the two read
    the same way.

    The daily digest is chosen over the hourly one for Phase 1 because it is the artifact a
    human reviews; the hourly family is the same renderer with a narrower filter and is not
    published until there is live data to fill it.

    Deliberately carries no build stamp. A ``Generated 19:00 UTC, build bld_…`` line would
    rewrite the day's digest on every batch whether or not anything happened that day -- the
    ADR-0006 failure in miniature. The digest is a rendering of events that carry their own
    provenance, and the manifest records which build wrote it.
    """
    day = date or ctx.date
    todays = [e for e in feed_order(events, ctx) if str(e["last_updated"])[:10] == day]

    out: list[str] = [synthetic_banner(ctx, root=DIGEST_TO_ROOT)]
    out.append(f"# Daily digest — {_fmt_day(day + 'T00:00:00Z')}\n\n")

    if not todays:
        out.append("_No events were updated on this day._\n")
        return _one_trailing_newline("".join(out))

    out.append(f"{len(todays)} event(s) updated.\n\n")
    for position, event in enumerate(todays, start=1):
        summary = event_summary(event)
        marks = _indicators(summary)
        suffix = f" — {' · '.join(marks)}" if marks else ""
        out.append(
            f"{position}. **{md_inline(summary['headline'])}**{suffix}  \n"
            f"   {md_inline(summary['status'])} · importance "
            f"{_fmt_score(float(summary['importance']))} · confidence "
            f"{_fmt_score(float(summary['confidence']))} · "
            f"{int(summary['independent_source_count'])} independent source(s) · "
            f"updated {_fmt_clock(str(summary['last_updated']))}  \n"
            f"   [{md_inline(summary['id'])}]"
            f"({DIGEST_TO_ROOT}{md_link_dest(summary['path'])})\n"
        )
    return _one_trailing_newline("".join(out))
