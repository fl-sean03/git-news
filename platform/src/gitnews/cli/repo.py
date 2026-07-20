"""Reading a published ledger. The consumer's half of the contract, and nothing else.

Guide §35.8 asks for a proof: a consumer inspecting only the latest diff must be able to
reconstruct what changed. This module is the reader that proof runs through, so its one
hard rule is that it reads **published artifacts only** -- ``latest.json``, ``events/``,
``updates/``, ``corrections/``, ``rankings/``, ``sources/registry.json``, and Git itself.
It never imports :mod:`gitnews.store` or the fixture corpus. If the prover could consult the
database the claim it proves would be vacuous, so the isolation is asserted in
``tests/unit/test_cli_isolation.py`` rather than left to discipline.

The same rule is why the change vocabulary here is read out of ``common.defs.json`` rather
than imported from :mod:`gitnews.publisher`. A third-party client has the public schema and
nothing else; anything this reader needs that the schema cannot supply is something the
published contract is missing.

**No clock.** ``--since 2h`` resolves against the ledger's own last publication --
``latest.json``'s ``generated_at`` -- not against the local wall clock. Three reasons, in
order of weight. It keeps the CLI a pure function of the repository, so two runs of the same
command against the same clone agree, which is what makes it usable as a test oracle
(BUILD_PLAN 2.3). It answers the question a consumer actually has after ``git pull``: what
moved in the last two hours *of the feed*, not of the reader's afternoon. And it degrades
honestly on a stale clone -- a feed that stopped publishing yesterday reports its last two
hours instead of silently reporting nothing.
"""

from __future__ import annotations

import functools
import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from gitnews.core import shift, sorted_records, validate_id, validate_ts

__all__ = [
    "CHANGE_TYPES",
    "MANIFEST_BUCKETS",
    "SYMBOLS",
    "SYMBOL_ORDER",
    "Change",
    "HistoryEntry",
    "NotFound",
    "PublishedArtifact",
    "Repository",
    "RepositoryError",
    "Update",
    "parse_duration",
    "parse_commit_range",
    "summarize",
    "symbol_counts",
]

#: The ten-value change vocabulary, in the order ``common.defs.json`` declares it
#: (BUILD_PLAN 2.5). Restated here as a fallback only -- :func:`change_types` prefers the
#: schema, which is the artifact a third-party client would read.
CHANGE_TYPES: Final[tuple[str, ...]] = (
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

#: The eleven manifest arrays: the ten change types plus the window transition ``removed``.
MANIFEST_BUCKETS: Final[tuple[str, ...]] = (*CHANGE_TYPES, "removed")

#: Commit-symbol projection (BUILD_PLAN 2.5). Duplicated from the publisher on purpose: a
#: consumer reading ``+14 ~9 !2 -1`` out of ``git log --oneline`` has to interpret it without
#: the code that wrote it, so the mapping belongs on both sides of the contract.
SYMBOLS: Final[Mapping[str, tuple[str, ...]]] = {
    "+": ("added",),
    "~": ("modified", "confirmed", "superseded", "merged", "split", "rank_changed"),
    "!": ("corrected", "retracted"),
    "-": ("removed",),
}

#: Emission order in a commit subject, matching the README's ``+14 ~9 !2 -1``.
SYMBOL_ORDER: Final[tuple[str, ...]] = ("+", "~", "!", "-")

_DURATION_RE: Final = re.compile(r"^(?P<count>\d+)(?P<unit>[mhdw])$")
_DURATION_HOURS: Final[Mapping[str, float]] = {
    "m": 1.0 / 60.0,
    "h": 1.0,
    "d": 24.0,
    "w": 24.0 * 7.0,
}

#: What may appear in a revision passed to ``--commits``. Deliberately narrow: these strings
#: reach ``git`` as argv entries, and although ``subprocess`` without a shell makes injection
#: impossible, a revision beginning with ``-`` would still be read as an option. Rejecting the
#: whole shape is cheaper than reasoning about which options are harmless (BUILD_PLAN 2.11).
_REVISION_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./@^~{}+-]*$")

#: Git's own field separator for machine-read log output. ``%x1f`` is US-ASCII UNIT
#: SEPARATOR, which cannot occur in a commit subject, so splitting is unambiguous where
#: splitting on a space or a tab would not be.
_LOG_FORMAT: Final = "%H%x1f%cd%x1f%s"


class RepositoryError(RuntimeError):
    """The repository could not be read, or does not contain what was asked for."""


class NotFound(RepositoryError):
    """A named record is not in this repository.

    Separate from :class:`RepositoryError` because the two mean different things to a
    caller: a missing event is a normal answer to a query about a ledger that has a rolling
    window, while an unreadable repository is a broken invocation.
    """


# --------------------------------------------------------------------------------------
# range specifiers
# --------------------------------------------------------------------------------------


def parse_duration(text: str) -> float:
    """``"2h"`` -> ``2.0`` hours. Accepts minutes, hours, days, weeks.

    Seconds are deliberately absent. Timestamps in this system carry second precision but
    the publication cadence is five minutes (README line 966), so a sub-minute window is a
    question the ledger has no way to answer differently from a one-minute one.
    """
    match = _DURATION_RE.match(text.strip())
    if match is None:
        raise RepositoryError(
            f"not a duration: {text!r}. Expected <number><unit> with unit in m, h, d, w "
            f"(for example 30m, 2h, 7d)."
        )
    return int(match["count"]) * _DURATION_HOURS[match["unit"]]


def parse_commit_range(text: str) -> tuple[str, str]:
    """``"A..B"`` -> ``("A", "B")``, with both revisions checked for shape."""
    if ".." not in text:
        raise RepositoryError(f"not a commit range: {text!r}. Expected A..B.")
    before, _, after = text.partition("..")
    revisions = (before.strip(), after.strip())
    for revision in revisions:
        if not _REVISION_RE.match(revision):
            raise RepositoryError(f"not a usable git revision: {revision!r}")
    return revisions


# --------------------------------------------------------------------------------------
# records
# --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Change:
    """One event's appearance in one update manifest.

    The manifest stores changes as eleven arrays of ids; this is the transposition into one
    row per event, which is the shape every consumer-side filter and every rendering wants.
    """

    event_id: str
    change_type: str
    update_id: str
    published_at: str

    @property
    def symbol(self) -> str:
        """The commit symbol this change projects onto, or ``""`` for ``metadata_only``."""
        for symbol in SYMBOL_ORDER:
            if self.change_type in SYMBOLS[symbol]:
                return symbol
        return ""


@dataclass(frozen=True, slots=True)
class Update:
    """One published batch: the manifest record plus where it was read from."""

    path: str
    record: Mapping[str, Any]

    @property
    def id(self) -> str:
        return str(self.record["id"])

    @property
    def published_at(self) -> str:
        return str(self.record["published_at"])

    @property
    def build_id(self) -> str:
        return str(self.record.get("build_id", ""))

    @property
    def base_commit(self) -> str | None:
        value = self.record.get("base_commit")
        return None if value is None else str(value)

    def changes(self) -> list[Change]:
        """Every change this batch reported, in declared bucket order then id ascending.

        Bucket order rather than alphabetical: ``added`` before ``metadata_only`` is the
        order of decreasing consequence, and it matches the order the update schema declares
        and the commit subject projects.
        """
        rows: list[Change] = []
        for bucket in MANIFEST_BUCKETS:
            for event_id in sorted_records(self.record.get(bucket, ()) or (), key=str):
                rows.append(
                    Change(
                        event_id=str(event_id),
                        change_type=bucket,
                        update_id=self.id,
                        published_at=self.published_at,
                    )
                )
        return rows


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """One committed version of one event file.

    Carries the commit that wrote it *and* the event state at that commit, because neither
    alone answers the question ``history`` is asked. The commit says when and under what
    subject; the state says what the record actually claimed at that point, which is the
    thing a reader auditing a correction needs to see.
    """

    commit: str
    committed_at: str
    subject: str
    version: int
    status: str
    last_change_type: str | None
    last_updated: str
    headline: str
    confidence: float
    importance: float


@dataclass(frozen=True, slots=True)
class PublishedArtifact:
    """One file in the published tree, with the schema its records must satisfy.

    ``records`` is empty for artifacts with no machine contract (``latest.md``, digests).
    Those still carry ``text`` so the fixture-banner check has something to look at.
    """

    path: str
    schema: str | None
    records: tuple[Any, ...]
    text: str


def summarize(event: Mapping[str, Any], path: str) -> dict[str, Any]:
    """Project a full event record onto the fields the CLI displays.

    Written here rather than reused from :mod:`gitnews.publisher` even though the field list
    largely coincides with ``EventSummary``. The publisher's projection is a *producer*
    decision about what to publish; this is a *consumer* decision about what to show, and
    binding the two would mean a rendering change could not be made without touching the
    published contract.
    """
    return {
        "confidence": float(event.get("confidence", 0.0)),
        "first_seen": str(event["first_seen"]),
        "headline": str(event["headline"]),
        "id": str(event["id"]),
        "importance": float(event.get("importance", 0.0)),
        "independent_source_count": int(event.get("independent_source_count", 0)),
        "last_change_type": event.get("last_change_type"),
        "last_updated": str(event["last_updated"]),
        "locations": list(event.get("locations", ())),
        "path": path,
        "status": str(event["status"]),
        "summary": str(event["summary"]),
        "topics": list(event.get("topics", ())),
        "version": int(event.get("version", 0)),
    }


def symbol_counts(changes: Sequence[Change]) -> dict[str, int]:
    """``{"+": 1, "~": 2, "!": 0, "-": 0}`` over a change set, in subject order."""
    counts = {symbol: 0 for symbol in SYMBOL_ORDER}
    for change in changes:
        if change.symbol:
            counts[change.symbol] += 1
    return counts


@functools.cache
def change_types() -> tuple[str, ...]:
    """The change vocabulary, preferring the published schema over the local constant.

    Read from ``common.defs.json`` so that a client built against a newer contract picks up
    a governance-approved addition without a code change, and falls back to
    :data:`CHANGE_TYPES` when the schema directory is not on disk -- a consumer holding only
    a data clone should still be able to run ``latest`` and ``diff``.
    """
    try:
        from gitnews.schemas import load_schema

        enum = load_schema("common.defs.json")["$defs"]["ChangeType"]["enum"]
    except Exception:  # noqa: BLE001 -- any failure here means "use the local copy"
        return CHANGE_TYPES
    return tuple(str(value) for value in enum)


@functools.cache
def enum_values(name: str) -> tuple[str, ...]:
    """A named enum from ``common.defs.json``, or ``()`` when the schemas are unavailable.

    Empty means "cannot check", which callers treat as "accept": rejecting a valid topic
    because a data-only clone has no ``schema/`` directory would be worse than accepting an
    invalid one and returning nothing.
    """
    try:
        from gitnews.schemas import load_schema

        return tuple(str(v) for v in load_schema("common.defs.json")["$defs"][name]["enum"])
    except Exception:  # noqa: BLE001
        return ()


# --------------------------------------------------------------------------------------
# the repository
# --------------------------------------------------------------------------------------


class Repository:
    """A published GIT News ledger on disk.

    Every accessor returns plain JSON-shaped data in a declared order. Nothing is cached
    across calls except the parse of individual files, because a ``watch`` loop would
    otherwise keep serving a snapshot from before the pull it is watching for.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).expanduser()
        if not self.root.is_dir():
            raise RepositoryError(f"not a directory: {self.root}")

    def __repr__(self) -> str:
        return f"Repository({str(self.root)!r})"

    # -- raw reads --------------------------------------------------------------------

    def path_of(self, relative: str) -> Path:
        return self.root / relative

    def exists(self, relative: str) -> bool:
        return (self.root / relative).is_file()

    def read_text(self, relative: str) -> str:
        target = self.root / relative
        try:
            return target.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise NotFound(f"no such file in this repository: {relative}") from None

    def read_json(self, relative: str) -> Any:
        text = self.read_text(relative)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise RepositoryError(f"{relative}: not valid JSON -- {exc}") from exc

    def read_jsonl(self, relative: str) -> list[Any]:
        rows: list[Any] = []
        for number, line in enumerate(self.read_text(relative).splitlines(), start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise RepositoryError(f"{relative}:{number}: not valid JSON -- {exc}") from exc
        return rows

    # -- latest -----------------------------------------------------------------------

    def latest(self) -> dict[str, Any]:
        """The ``latest.json`` document."""
        if not self.exists("latest.json"):
            raise NotFound(
                f"{self.root} does not look like a published GIT News ledger: no latest.json. "
                f"Pass --repo, or clone the feed first."
            )
        record = self.read_json("latest.json")
        if not isinstance(record, dict):
            raise RepositoryError("latest.json is not a JSON object")
        return record

    def summaries(self) -> list[dict[str, Any]]:
        """The active feed, in the order the publisher wrote it.

        Not re-sorted. ``latest.json`` is already in the pinned feed order (rank_score desc,
        last_updated desc, id asc) and re-deriving it here would need a build time -- which
        is exactly the wall-clock dependency this module refuses to have.
        """
        return [dict(e) for e in self.latest().get("events", ())]

    def anchor(self) -> str:
        """The instant relative durations are measured back from.

        ``latest.json``'s ``generated_at``, falling back to the newest update manifest for a
        partial clone that has ``updates/`` but no feed file.
        """
        if self.exists("latest.json"):
            generated = self.latest().get("generated_at")
            if generated:
                return validate_ts(str(generated))
        updates = self.updates()
        if updates:
            return updates[-1].published_at
        raise NotFound(
            "cannot resolve a time anchor: this repository has neither latest.json nor any "
            "update manifest. Pass --from/--to or --commits instead."
        )

    def data_status(self) -> str:
        """``"fixture"`` or ``"live"`` for the ledger as a whole.

        Read from ``latest.json`` and then from the newest manifest, because the label has to
        be discoverable before any particular record is fetched -- a reader must be told the
        feed is synthetic by the first line of the first command they run (BUILD_PLAN 2.10).
        Unknown, rather than assumed live, when neither artifact exists.
        """
        for getter in (lambda: self.latest(), lambda: self.updates()[-1].record):
            try:
                value = getter().get("data_status")
            except (RepositoryError, IndexError):
                continue
            if value:
                return str(value)
        return "unknown"

    # -- events -----------------------------------------------------------------------

    def event_file(self, event_id: str) -> str:
        """Repository-relative path of one event's file.

        The id is validated before it reaches the filesystem. It is interpolated into a glob
        and joined onto a path, so an unvalidated value would be a traversal; ``ID_RE``
        admits only ``evt_`` plus 26 Crockford base32 characters, which cannot contain a
        separator (BUILD_PLAN 2.11).
        """
        validate_id(event_id, "evt")
        for summary in self.summaries() if self.exists("latest.json") else ():
            if str(summary.get("id")) == event_id:
                return str(summary["path"])
        matches = sorted((self.root / "events").rglob(f"{event_id}.json"))
        if not matches:
            raise NotFound(f"no such event in this repository: {event_id}")
        return matches[0].relative_to(self.root).as_posix()

    def event(self, event_id: str) -> dict[str, Any]:
        """One full event record."""
        record = self.read_json(self.event_file(event_id))
        if not isinstance(record, dict):
            raise RepositoryError(f"{event_id}: event file is not a JSON object")
        return record

    def event_paths(self) -> list[str]:
        """Every event file in the repository, path ascending."""
        events = self.root / "events"
        if not events.is_dir():
            return []
        return [
            p.relative_to(self.root).as_posix() for p in sorted(events.rglob("evt_*.json"))
        ]

    def events(self) -> list[tuple[str, dict[str, Any]]]:
        """``(path, record)`` for every event file, path ascending."""
        return [(path, self.read_json(path)) for path in self.event_paths()]

    # -- updates ----------------------------------------------------------------------

    def update_paths(self) -> list[str]:
        updates = self.root / "updates"
        if not updates.is_dir():
            return []
        return [
            p.relative_to(self.root).as_posix() for p in sorted(updates.rglob("*.jsonl"))
        ]

    def updates(self) -> list[Update]:
        """Every update manifest, ``published_at`` then path ascending.

        One file may hold several rows -- the format is JSONL and a future batching change
        could put more than one manifest in a minute -- so rows are flattened rather than
        assumed one-per-file.
        """
        found: list[Update] = []
        for path in self.update_paths():
            for record in self.read_jsonl(path):
                if isinstance(record, dict):
                    found.append(Update(path=path, record=record))
        return sorted_records(found, key=lambda u: (u.published_at, u.path, u.id))

    def latest_update(self) -> Update:
        """The most recent batch: the one ``diff`` reports when given no range.

        This is guide §35.8's case exactly -- "inspect only the latest diff" -- so it is the
        default rather than an option.
        """
        updates = self.updates()
        if not updates:
            raise NotFound("this repository contains no update manifests")
        return updates[-1]

    def updates_between(self, start: str, end: str) -> list[Update]:
        """Manifests published in ``(start, end]``.

        Half-open at the bottom so that ``--since 2h`` following a build at exactly the
        boundary does not re-report the batch the previous invocation already showed, and
        closed at the top so ``--to`` includes the batch named by it.
        """
        validate_ts(start)
        validate_ts(end)
        return [u for u in self.updates() if start < u.published_at <= end]

    def updates_since(self, hours: float, *, anchor: str | None = None) -> list[Update]:
        end = anchor or self.anchor()
        return self.updates_between(shift(end, hours=-hours), end)

    def updates_in_range(self, first: str, last: str) -> list[Update]:
        """Manifests whose files were touched by the commit range ``first..last``.

        Resolved through ``git diff --name-only`` rather than by timestamp, because a commit
        range is a question about history and the two answers genuinely differ: a republished
        or backfilled manifest carries its original ``published_at`` and would fall outside
        any time window that contained the commit which introduced it.
        """
        output = self._git(
            ["diff", "--name-only", f"{first}..{last}", "--", "updates/"]
        )
        found: list[Update] = []
        for line in output.splitlines():
            path = line.strip()
            if not path:
                continue
            for record in self._read_jsonl_at(last, path):
                if isinstance(record, dict):
                    found.append(Update(path=path, record=record))
        return sorted_records(found, key=lambda u: (u.published_at, u.path, u.id))

    # -- corrections, registry, rankings ----------------------------------------------

    def corrections(self) -> list[dict[str, Any]]:
        """Every correction record, ``published_at`` then ``id`` ascending."""
        directory = self.root / "corrections"
        if not directory.is_dir():
            return []
        rows: list[dict[str, Any]] = []
        for path in sorted(directory.glob("*.jsonl")):
            relative = path.relative_to(self.root).as_posix()
            rows.extend(r for r in self.read_jsonl(relative) if isinstance(r, dict))
        return sorted_records(rows, key=lambda r: (str(r["published_at"]), str(r["id"])))

    def registry(self) -> dict[str, Any]:
        if not self.exists("sources/registry.json"):
            raise NotFound("this repository has no sources/registry.json")
        record = self.read_json("sources/registry.json")
        if not isinstance(record, dict):
            raise RepositoryError("sources/registry.json is not a JSON object")
        return record

    def ranking(self, profile: str) -> dict[str, Any]:
        relative = f"rankings/{profile}.json"
        if not self.exists(relative):
            raise NotFound(f"this repository has no {relative}")
        record = self.read_json(relative)
        if not isinstance(record, dict):
            raise RepositoryError(f"{relative} is not a JSON object")
        return record

    def ranking_entry(self, profile: str, event_id: str) -> dict[str, Any] | None:
        """One event's row in a profile's ranking, or ``None`` if it is not ranked.

        The published row is the only place ``freshness`` and ``rank_score`` exist, and
        reading them rather than recomputing is what lets ``explain-rank`` show the
        time-dependent block without the CLI owning a clock (ADR-0006).
        """
        for entry in self.ranking(profile).get("entries", ()):
            if str(entry.get("event_id")) == event_id:
                return dict(entry)
        return None

    # -- artifacts (for `validate`) ---------------------------------------------------

    def artifacts(self) -> list[PublishedArtifact]:
        """Every published artifact, with the schema each of its records must satisfy.

        Ordered by path so a validation report reads the same way twice, and so the first
        failure reported is stable across runs.
        """
        found: list[PublishedArtifact] = []

        def add_json(relative: str, schema: str | None) -> None:
            if not self.exists(relative):
                return
            text = self.read_text(relative)
            found.append(
                PublishedArtifact(relative, schema, (self.read_json(relative),), text)
            )

        def add_jsonl(relative: str, schema: str | None) -> None:
            if not self.exists(relative):
                return
            text = self.read_text(relative)
            found.append(
                PublishedArtifact(relative, schema, tuple(self.read_jsonl(relative)), text)
            )

        add_json("latest.json", "latest")
        # latest.jsonl's lines are EventSummary objects, which have no standalone schema
        # file -- they are a $def inside latest.schema.json. They are checked instead by
        # `_check_feed_agreement`, against latest.json, which is the stronger statement:
        # the two files must not merely both be valid, they must be the same feed.
        add_jsonl("latest.jsonl", None)
        for relative in ("latest.md",):
            if self.exists(relative):
                found.append(PublishedArtifact(relative, None, (), self.read_text(relative)))
        for path in self.event_paths():
            add_json(path, "event")
        for path in self.update_paths():
            add_jsonl(path, "update")
        directory = self.root / "corrections"
        if directory.is_dir():
            for path in sorted(directory.glob("*.jsonl")):
                add_jsonl(path.relative_to(self.root).as_posix(), "correction")
        directory = self.root / "rankings"
        if directory.is_dir():
            for path in sorted(directory.glob("*.json")):
                add_json(path.relative_to(self.root).as_posix(), "ranking")
        add_json("sources/registry.json", "source-registry")
        directory = self.root / "digests"
        if directory.is_dir():
            for path in sorted(directory.rglob("*.md")):
                relative = path.relative_to(self.root).as_posix()
                found.append(PublishedArtifact(relative, None, (), self.read_text(relative)))

        return sorted_records(found, key=lambda a: a.path)

    # -- git --------------------------------------------------------------------------

    @property
    def is_git(self) -> bool:
        return (self.root / ".git").exists()

    def history(self, event_id: str) -> list[HistoryEntry]:
        """Every committed version of one event, oldest first.

        Oldest first rather than ``git log``'s newest first: this is a version history, and
        reading it top to bottom should follow the story the way it happened. The commit
        hashes are printed alongside, so anyone wanting Git's own ordering has what they need
        to ask Git.
        """
        relative = self.event_file(event_id)
        if not self.is_git:
            raise RepositoryError(
                f"{self.root} is not a git repository, so it has no version history"
            )
        output = self._git(
            [
                "log",
                f"--format={_LOG_FORMAT}",
                "--date=format-local:%Y-%m-%dT%H:%M:%SZ",
                "--",
                relative,
            ]
        )
        entries: list[HistoryEntry] = []
        for line in reversed(output.splitlines()):
            if not line.strip():
                continue
            sha, _, rest = line.partition("\x1f")
            when, _, subject = rest.partition("\x1f")
            state = self._read_json_at(sha, relative)
            if state is None:
                continue
            entries.append(
                HistoryEntry(
                    commit=sha,
                    committed_at=when,
                    subject=subject,
                    version=int(state.get("version", 0)),
                    status=str(state.get("status", "")),
                    last_change_type=state.get("last_change_type"),
                    last_updated=str(state.get("last_updated", "")),
                    headline=str(state.get("headline", "")),
                    confidence=float(state.get("confidence", 0.0)),
                    importance=float(state.get("importance", 0.0)),
                )
            )
        return entries

    def _git(self, args: Sequence[str]) -> str:
        """Run one read-only git command under a pinned environment.

        The environment is controlled for the same reason the publisher controls it: Git
        reads date formatting, pager choice, and output decoration from config files anywhere
        on the machine, and a developer's ``~/.gitconfig`` must not be able to change what
        this tool reports. ``TZ=UTC`` is what makes ``format-local`` emit the canonical
        timestamp the rest of the system uses.
        """
        if not self.is_git:
            raise RepositoryError(f"not a git repository: {self.root}")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": "/nonexistent",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "TZ": "UTC",
            "LC_ALL": "C",
            "LANG": "C",
        }
        completed = subprocess.run(
            ["git", "--no-pager", *args],
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RepositoryError(
                f"git {' '.join(args)} failed ({completed.returncode}): "
                f"{completed.stderr.strip()}"
            )
        return completed.stdout

    def _read_json_at(self, revision: str, relative: str) -> dict[str, Any] | None:
        text = self._show(revision, relative)
        if text is None:
            return None
        try:
            record = json.loads(text)
        except json.JSONDecodeError:
            return None
        return record if isinstance(record, dict) else None

    def _read_jsonl_at(self, revision: str, relative: str) -> list[Any]:
        """JSONL rows at a revision, falling back to the working tree.

        The fallback matters for the ordinary case: asking for a range ending at ``HEAD``,
        the working-tree copy is the same bytes and reading it avoids a subprocess per file.
        """
        if self.exists(relative):
            return self.read_jsonl(relative)
        text = self._show(revision, relative)
        if text is None:
            return []
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def _show(self, revision: str, relative: str) -> str | None:
        try:
            return self._git(["show", f"{revision}:{relative}"])
        except RepositoryError:
            return None


def as_timestamp(value: str) -> str:
    """Validate a user-supplied timestamp, with a message that names the format."""
    try:
        return validate_ts(value)
    except ValueError as exc:
        raise RepositoryError(
            f"not a timestamp: {value!r}. Expected YYYY-MM-DDTHH:MM:SSZ, for example "
            f"2026-07-19T18:00:00Z."
        ) from exc

