"""The publication transaction (guide §16.3).

Thirteen steps, in order, with one invariant: **if any step before step 11 fails, the
repository is untouched.** Everything is generated into a temporary directory and validated
there; the working repository is not written to until every artifact has passed its schema
and every integrity check has held. A publisher that wrote files and then discovered an
invalid one would leave a repository that is neither the old state nor the new state, and
"Invalid artifacts cannot enter the main branch" (README line 823) would be a hope rather
than a property.

The commit is executed through ``subprocess`` with a fully explicit environment. This is not
defensiveness: Git reads author and committer dates from the environment, identity from
config files anywhere on the machine, and line-ending policy from ``core.autocrlf``. Any of
those varying between two machines produces two different commit hashes for identical
content, and the Phase 1 exit gate is byte-identical rebuild. So global and system config are
routed to ``/dev/null``, both dates are pinned from ``BuildContext``, and every setting that
could rewrite bytes -- **including the hook path** -- is passed as an explicit ``-c``
override.

Hooks are named explicitly because ``--no-verify`` is not enough and reads as though it
were. It skips ``pre-commit`` and ``commit-msg``; it does not skip ``prepare-commit-msg``,
which runs *before* it and may rewrite the message wholesale. A repository with such a hook
installed produced a different commit hash for an identical tree, and the ledger's own
commit message silently carried text the publisher did not write. ``core.hooksPath`` is
therefore pinned at a path that cannot exist.
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from gitnews.core import to_epoch_ms, write_text
from gitnews.schemas import SchemaValidationError, load_schema, validate_or_raise

from gitnews.publisher.context import BuildContext
from gitnews.publisher.manifest import MANIFEST_BUCKETS, has_changes

__all__ = [
    "Artifact",
    "GitError",
    "NO_HOOKS_PATH",
    "NO_QUOTATION",
    "PublicationAborted",
    "TransactionResult",
    "commit_env",
    "git_config_overrides",
    "head_commit",
    "integrity_check",
    "max_quote_chars",
    "read_published_events",
    "read_published_window",
    "run_git",
    "transact",
    "validate_artifacts",
]

#: Where ``core.hooksPath`` is pointed. Any path that cannot contain an executable does the
#: job; a named constant makes the intent greppable and the test able to assert on it.
NO_HOOKS_PATH: Final = "/nonexistent"

#: Config forced on the command line. Global and system config are already routed to
#: ``/dev/null`` by :func:`commit_env`; these cover settings whose *defaults* can still
#: rewrite bytes or block a non-interactive run.
GIT_CONFIG_OVERRIDES: Final = (
    "commit.gpgsign=false",
    "core.autocrlf=false",
    "core.safecrlf=false",
    "core.fileMode=false",
    # Every hook, not just the ones --no-verify covers. `prepare-commit-msg` runs before
    # --no-verify takes effect and can rewrite the commit message, which changes the commit
    # hash for an identical tree -- the exact thing the determinism gate measures.
    f"core.hooksPath={NO_HOOKS_PATH}",
    "gc.auto=0",
    "i18n.commitEncoding=UTF-8",
)


#: ``redistribution`` values under which no quotation at all is permitted
#: (``source.schema.json``: ``none`` may not be redistributed, ``metadata_only`` permits
#: title, URL, publisher and timestamps and nothing more).
NO_QUOTATION: Final = ("none", "metadata_only")


@functools.cache
def max_quote_chars() -> int:
    """The absolute ceiling on quotation from one source document, in characters.

    Read out of ``claim.schema.json`` rather than restated here, so the gate and the frozen
    contract cannot drift (guide §8.6). It is the same 300 that ``AccessPolicy`` bounds
    ``quotation_limit`` by; a source whose own limit is lower takes precedence, and the
    schema cap applies regardless.
    """
    evidence = load_schema("claim")["$defs"]["Evidence"]
    return int(evidence["properties"]["quote"]["maxLength"])


class GitError(RuntimeError):
    """A git subprocess failed. Carries the command and its stderr."""

    def __init__(self, args: Sequence[str], returncode: int, stderr: str) -> None:
        self.args_run = tuple(args)
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"git {' '.join(args)} failed ({returncode}): {stderr.strip()}")


class PublicationAborted(RuntimeError):
    """The transaction refused to write. The repository is unchanged.

    Distinct from :class:`GitError` because the two demand different responses: an abort
    means the build produced something the gate rejected and the operator must look at the
    data, while a ``GitError`` means the repository or the environment is wrong.
    """


@dataclass(frozen=True, slots=True)
class Artifact:
    """One file this build would write.

    Content is text, not a path, because every renderer is pure (see
    :mod:`gitnews.publisher.render`) and because validating the exact string that will be
    written -- rather than the object it came from -- is what closes the gap where a
    serializer bug produces a valid object and an invalid file.
    """

    path: str
    text: str
    schema: str | None = None

    def records(self) -> list[Any]:
        """Parse back the JSON records this artifact contains.

        Re-parsing what was just serialized looks redundant and is the entire point: the
        publication gate must validate the bytes destined for the repository, not the
        in-memory objects that produced them.
        """
        if self.path.endswith(".jsonl"):
            return [json.loads(line) for line in self.text.splitlines() if line.strip()]
        if self.path.endswith(".json"):
            return [json.loads(self.text)]
        return []


@dataclass(frozen=True, slots=True)
class TransactionResult:
    """What the transaction did, including when it deliberately did nothing."""

    committed: bool
    commit: str | None
    base_commit: str | None
    written: tuple[str, ...] = ()
    reason: str | None = None


# --------------------------------------------------------------------------------------
# git plumbing
# --------------------------------------------------------------------------------------


def commit_env(ctx: BuildContext, *, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment every git call in a publication runs under.

    Both dates are pinned from ``ctx.build_time`` in Git's raw ``<epoch> <offset>`` form.
    Raw rather than RFC 3339: Git's date parser accepts many spellings and normalizes them,
    and a format it merely *accepts* is one whose interpretation could change. The epoch form
    is the value Git stores, so nothing is interpreted at all.

    ``GIT_CONFIG_GLOBAL`` and ``GIT_CONFIG_SYSTEM`` point at ``/dev/null`` so a developer's
    ``~/.gitconfig`` -- a ``user.email``, a commit template, a ``gpgsign = true`` -- cannot
    reach the commit. Without this, two machines produce two hashes for one tree and the
    determinism gate silently depends on whose laptop ran it.
    """
    stamp = f"{to_epoch_ms(ctx.build_time) // 1000} +0000"
    env: dict[str, str] = {
        "PATH": (base or os.environ).get("PATH", "/usr/bin:/bin"),
        "HOME": "/nonexistent",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": ctx.author_name,
        "GIT_AUTHOR_EMAIL": ctx.author_email,
        "GIT_AUTHOR_DATE": stamp,
        "GIT_COMMITTER_NAME": ctx.author_name,
        "GIT_COMMITTER_EMAIL": ctx.author_email,
        "GIT_COMMITTER_DATE": stamp,
        # Locale and timezone affect Git's own output formatting. Pinned so parsing is
        # stable and so no locale-dependent string can reach an artifact.
        "TZ": "UTC",
        "LC_ALL": "C",
        "LANG": "C",
    }
    return env


def git_config_overrides() -> list[str]:
    """``-c key=value`` arguments applied to every git invocation."""
    args: list[str] = []
    for override in GIT_CONFIG_OVERRIDES:
        args.extend(["-c", override])
    return args


def run_git(
    args: Sequence[str], *, cwd: Path, env: Mapping[str, str], check: bool = True
) -> str:
    """Run one git command and return its stdout."""
    command = ["git", *git_config_overrides(), *args]
    completed = subprocess.run(
        command,
        cwd=str(cwd),
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
    )
    if check and completed.returncode != 0:
        raise GitError(args, completed.returncode, completed.stderr)
    return completed.stdout


def head_commit(repo: Path, env: Mapping[str, str]) -> str | None:
    """The current HEAD, or ``None`` in a repository with no commits yet.

    An empty repository is a normal first-publication state, not an error, so the absence of
    HEAD is a value rather than an exception -- it becomes the manifest's null ``base_commit``.
    """
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo),
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


# --------------------------------------------------------------------------------------
# reading previously published state
# --------------------------------------------------------------------------------------


def read_published_events(repo: Path) -> dict[str, dict[str, Any]]:
    """Every event file currently in the repository, keyed by event id.

    Read from the working tree rather than from ``git show``, because the working tree is
    what the next write compares against and what a partial previous run would have left
    behind. Paths are walked in sorted order so a filesystem's directory ordering cannot
    influence anything downstream.
    """
    events_dir = repo / "events"
    if not events_dir.is_dir():
        return {}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(events_dir.rglob("evt_*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        found[str(record["id"])] = record
    return found


def read_published_window(repo: Path) -> list[str]:
    """The event ids listed in the repository's ``latest.json``.

    ``latest.json`` *is* the published active window, so it is the honest source for what was
    listed last time. Reconstructing the previous window by recomputing the membership rule
    against old data would answer a different question -- what the window would have been --
    and would report spurious ``removed`` entries whenever the rule itself changed.
    """
    path = repo / "latest.json"
    if not path.is_file():
        return []
    record = json.loads(path.read_text(encoding="utf-8"))
    return [str(e["id"]) for e in record.get("events", ())]


# --------------------------------------------------------------------------------------
# the gate
# --------------------------------------------------------------------------------------


def validate_artifacts(artifacts: Iterable[Artifact]) -> None:
    """Validate every record of every artifact against its public schema.

    Every failure is collected before raising. A build that reported one error per run would
    turn a schema mismatch across forty event files into forty builds.
    """
    failures: list[str] = []
    for artifact in artifacts:
        if artifact.schema is None:
            continue
        try:
            records = artifact.records()
        except json.JSONDecodeError as exc:  # a renderer emitted non-JSON
            failures.append(f"{artifact.path}: not valid JSON: {exc}")
            continue
        for index, record in enumerate(records):
            try:
                validate_or_raise(record, artifact.schema)
            except SchemaValidationError as exc:
                where = f"{artifact.path}" if len(records) == 1 else f"{artifact.path}:{index + 1}"
                failures.append(f"{where}: {exc}")
    if failures:
        raise PublicationAborted(
            "refusing to publish: "
            f"{len(failures)} artifact(s) failed schema validation\n" + "\n".join(failures)
        )


def integrity_check(
    artifacts: Sequence[Artifact],
    manifest: Mapping[str, Any],
    ctx: BuildContext,
    *,
    source_policies: Mapping[str, Mapping[str, Any]] | None = None,
) -> None:
    """Cross-artifact invariants that no single schema can express.

    JSON Schema validates records in isolation. These are the statements that only make sense
    across a whole build, and each of them has a failure mode that would otherwise reach a
    consumer as silently wrong data rather than as a broken file.

    ``source_policies`` maps a source document id to that document's own access terms --
    ``quotation_limit`` and ``redistribution``. Optional because those fields live on the
    full ``SourceDocument`` record in the store and are deliberately not projected onto the
    ``EmbeddedSource`` an event publishes, so a caller holding only events cannot supply
    them. The schema-level ceiling in :func:`max_quote_chars` applies either way; a supplied
    policy can only make the gate stricter, never looser.
    """
    failures: list[str] = []

    # counts[k] == len(arrays[k]). The manifest publishes both so a consumer can decide
    # whether to fetch a batch from the counts alone; if they disagree, that decision is made
    # on a lie.
    for bucket in MANIFEST_BUCKETS:
        declared = int(manifest.get("counts", {}).get(bucket, -1))
        actual = len(manifest.get(bucket, ()))
        if declared != actual:
            failures.append(f"manifest counts.{bucket}={declared} but len({bucket})={actual}")

    # An event may appear in at most one bucket. Two buckets would make `last_change_type`
    # ambiguous and would double-count the event in the commit subject.
    seen: dict[str, str] = {}
    for bucket in MANIFEST_BUCKETS:
        for event_id in manifest.get(bucket, ()):
            if event_id in seen:
                failures.append(
                    f"{event_id} classified as both {seen[event_id]} and {bucket}"
                )
            seen[str(event_id)] = bucket

    # Every event file must sit at the path its own first_seen implies, or `path` fields in
    # latest.* and rankings/* point at files that are not there.
    for artifact in artifacts:
        if not artifact.path.startswith("events/"):
            continue
        for record in artifact.records():
            expected = _event_path_of(record)
            if artifact.path != expected:
                failures.append(
                    f"{artifact.path}: first_seen implies {expected}"
                )

    # Duplicate output paths mean one renderer silently overwrote another.
    paths = [a.path for a in artifacts]
    duplicates = sorted({p for p in paths if paths.count(p) > 1})
    for path in duplicates:
        failures.append(f"{path}: written by more than one renderer")

    # Every artifact must carry the build's data_status. A fixture build that emitted one
    # unlabelled record would put synthetic news in a public repository with nothing marking
    # it as synthetic -- the single failure mode BUILD_PLAN 2.10 exists to prevent.
    for artifact in artifacts:
        if artifact.schema is None:
            continue
        for record in artifact.records():
            if isinstance(record, dict) and record.get("data_status") != ctx.data_status:
                failures.append(
                    f"{artifact.path}: data_status is "
                    f"{record.get('data_status')!r}, expected {ctx.data_status!r}"
                )

    if ctx.is_fixture:
        for artifact in artifacts:
            if artifact.path.endswith(".md") and "SYNTHETIC DATA" not in artifact.text:
                failures.append(f"{artifact.path}: fixture Markdown without a synthetic-data banner")

    registry = _published_registry(artifacts)
    for artifact in artifacts:
        if not artifact.path.startswith("events/"):
            continue
        for record in artifact.records():
            failures.extend(_unique_id_failures(artifact.path, record))
            failures.extend(
                _quotation_failures(artifact.path, record, source_policies or {})
            )
            failures.extend(_registry_drift_failures(artifact.path, record, registry))

    if failures:
        raise PublicationAborted(
            f"refusing to publish: {len(failures)} integrity check(s) failed\n"
            + "\n".join(failures)
        )


def _event_path_of(record: Mapping[str, Any]) -> str:
    from gitnews.publisher.render import event_path

    return event_path(record)


#: Publisher-level fields copied onto every source document. Independence is deliberately
#: NOT here: it is a property of the *document*, not the publisher, because a syndicated
#: copy is not independent of the story it reproduces even though its publisher normally is
#: its own group. See ADR-0016.
_DENORMALIZED_PUBLISHER_FIELDS: Final = (
    ("publisher_name", "name"),
    ("reliability_tier", "reliability_tier"),
)


def _published_registry(artifacts: Sequence[Artifact]) -> dict[str, Mapping[str, Any]]:
    """Index the publisher registry being published in this same build, by publisher id."""
    for artifact in artifacts:
        if artifact.path != "sources/registry.json":
            continue
        for record in artifact.records():
            return {
                str(p["id"]): p
                for p in record.get("publishers", ())
                if isinstance(p, Mapping) and "id" in p
            }
    return {}


def _registry_drift_failures(
    path: str,
    record: Mapping[str, Any],
    registry: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Every denormalized publisher fact on a source must match the registry (ADR-0016).

    ``publisher_name`` and ``reliability_tier`` are copied onto each source document so a
    consumer can read one event file and understand it without fetching and joining a second
    one -- self-containment is a distribution requirement for a ledger shipped as files in
    Git, not a convenience.

    The cost of that copy is staleness, and ADR-0009 named the consequence precisely: a
    stale ``reliability_tier`` is a correctness bug in the layer that decides what counts as
    confirmed, because confirmation ruleset v1 reads the tier off the document. A tier
    demoted in the registry but not on the documents would keep satisfying R1/R2/R3 forever.

    So the copy is checked rather than trusted. Disagreement aborts the build: the registry
    is authoritative, and "authoritative" is an empty word if nothing ever compares them.
    Publishing a corroboration count derived from two disagreeing sources of truth is worse
    than not publishing.
    """
    failures: list[str] = []
    if not registry:
        return failures
    for source in record.get("sources", ()):
        if not isinstance(source, Mapping):
            continue
        publisher = registry.get(str(source.get("publisher_id")))
        if publisher is None:
            failures.append(
                f"{path}: source {source.get('id')} cites publisher "
                f"{source.get('publisher_id')!r}, which is not in the published registry"
            )
            continue
        for on_document, on_publisher in _DENORMALIZED_PUBLISHER_FIELDS:
            copied, authoritative = source.get(on_document), publisher.get(on_publisher)
            if authoritative is not None and copied != authoritative:
                failures.append(
                    f"{path}: source {source.get('id')} has {on_document}={copied!r} but the "
                    f"registry says {authoritative!r} for {source.get('publisher_id')}"
                )
    return failures


def _unique_id_failures(path: str, record: Mapping[str, Any]) -> list[str]:
    """``claims[]``, ``sources[]`` and ``entities[]`` must have unique ids.

    The renderer sorts these three arrays by ``id``. That order is only total if the ids are
    unique, and nothing before this point establishes that: ``uniqueItems`` in the schema
    compares whole objects, so two entries sharing an id and differing in a name or a title
    validate. The store checks id uniqueness for publishers, source documents and
    corrections, but never inside an event -- and the publisher is the last gate, so the
    check has to exist here whether or not a particular store also does it.

    ``canonical_json`` in the renderer's sort key means a duplicate would no longer produce
    unstable *bytes*. It would still produce a record that names one id twice, which is a
    data defect a consumer resolving ``evidence.source_id`` would silently half-see.
    """
    failures: list[str] = []
    for array in ("claims", "sources", "entities"):
        seen: dict[str, int] = {}
        for entry in record.get(array, ()):
            if not isinstance(entry, Mapping) or "id" not in entry:
                continue
            entry_id = str(entry["id"])
            seen[entry_id] = seen.get(entry_id, 0) + 1
        for entry_id, count in seen.items():  # dict order == first-appearance order
            if count > 1:
                failures.append(f"{path}: {array}[] has {count} entries with id {entry_id}")
    return failures


def _declared_limit(policy: Mapping[str, Any], ceiling: int) -> int:
    """A document's own ``quotation_limit``, or the schema ceiling if it declared none.

    Falling back *up* to the ceiling rather than down to zero, because a missing field means
    "this store does not record the limit", not "this publisher forbids quotation" -- and a
    gate that refused every build against a store lacking the field would be turned off.
    """
    declared = policy.get("quotation_limit")
    return ceiling if declared is None else int(declared)


def _quotation_failures(
    path: str,
    record: Mapping[str, Any],
    source_policies: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Enforce the quotation limit before anything is published (guide §25.1).

    The schema caps a single ``quote`` at 300 characters and that is the only enforcement
    that existed. It is not sufficient, because the cap is per *quote* and an event may
    carry any number of claims: forty claims each quoting 300 characters of one document
    republishes 12,000 contiguous characters of it, one chunk at a time, and every record
    validates. "GIT News does not republish full articles" was a sentence in the README with
    no code behind it.

    So the limit is enforced twice: per quote, and per ``(event, source_id)`` in aggregate.
    The aggregate is what makes it a limit on how much of a *document* is republished, which
    is what the licence and the guide are actually about. It is scoped to one event rather
    than to the whole build because only changed events are re-rendered -- a cross-event sum
    would make a legal verdict depend on which events happened to be in the batch, and the
    same corpus would pass or fail according to batch composition.

    **Abort, never truncate.** ``scrub_text`` removes hostile characters rather than
    rejecting them because those characters are never editorially meaningful. A quote's
    length is: silently shortening one publishes an altered string still labelled verbatim,
    beside a ``span_hash`` that no longer covers it, which is a misquote presented as a
    quotation. Refusing is the only option that does not put a falsehood in the ledger, and
    a build that refuses leaves the repository untouched and says why.
    """
    failures: list[str] = []
    ceiling = max_quote_chars()
    known_sources = {str(s["id"]) for s in record.get("sources", ()) if isinstance(s, Mapping)}
    totals: dict[str, int] = {}

    for claim in record.get("claims", ()):
        if not isinstance(claim, Mapping):
            continue
        claim_id = str(claim.get("id", "?"))
        for edge in claim.get("evidence", ()):
            if not isinstance(edge, Mapping):
                continue
            source_id = str(edge.get("source_id", ""))
            # claim.schema.json states that evidence must cite a source in the parent
            # event's sources[] and that JSON Schema cannot express it. This is where it is
            # expressed for published artifacts -- and it is a precondition for the rest of
            # this function, which has to attribute every quote to a document.
            if source_id not in known_sources:
                failures.append(
                    f"{path}: claim {claim_id} cites {source_id}, "
                    f"which is not in the event's sources[]"
                )
            quote = edge.get("quote")
            if quote is None:
                continue
            length = len(str(quote))
            totals[source_id] = totals.get(source_id, 0) + length
            if length > ceiling:
                failures.append(
                    f"{path}: claim {claim_id} quotes {length} characters of {source_id}; "
                    f"the schema ceiling is {ceiling}"
                )
            policy = source_policies.get(source_id)
            if policy is None:
                continue
            redistribution = str(policy.get("redistribution", ""))
            if redistribution in NO_QUOTATION:
                failures.append(
                    f"{path}: claim {claim_id} quotes {source_id}, whose redistribution is "
                    f"{redistribution!r} and permits no quotation"
                )
            limit = _declared_limit(policy, ceiling)
            if length > limit:
                failures.append(
                    f"{path}: claim {claim_id} quotes {length} characters of {source_id}; "
                    f"that document's quotation_limit is {limit}"
                )

    for source_id, total in totals.items():  # dict order == first-appearance order
        policy = source_policies.get(source_id)
        limit = ceiling if policy is None else min(ceiling, _declared_limit(policy, ceiling))
        if total > limit:
            failures.append(
                f"{path}: quotes {total} characters of {source_id} across all claims; "
                f"the limit for that document is {limit}"
            )
    return failures


# --------------------------------------------------------------------------------------
# the transaction
# --------------------------------------------------------------------------------------


def transact(
    repo: Path,
    artifacts: Sequence[Artifact],
    manifest: Mapping[str, Any],
    message: str,
    ctx: BuildContext,
    *,
    source_policies: Mapping[str, Mapping[str, Any]] | None = None,
) -> TransactionResult:
    """The thirteen-step publication transaction (guide §16.3).

    1.  resolve the repository and refuse anything that is not one
    2.  read the base commit (``None`` in a fresh repository)
    3.  refuse to run against a dirty working tree
    4.  open a temporary staging directory
    5.  write every artifact into staging -- never into the repository
    6.  validate every staged record against its public schema
    7.  run the cross-artifact integrity checks
    8.  abort, without writing, if the manifest reports no changes
    9.  diff staging against the working tree
    10. abort, without writing, if that diff is empty
    11. copy the changed files into the repository
    12. stage them with ``git add``
    13. commit under the pinned environment, and return the new hash

    Steps 3 and 8-10 are aborts rather than failures: the repository is left exactly as it
    was and the caller is told why. Only steps 11-13 touch the repository, and by then
    everything that could reject the build already has.
    """
    # 1
    if not (repo / ".git").exists():
        raise GitError(("rev-parse",), 128, f"not a git repository: {repo}")
    env = commit_env(ctx)

    # 2
    base = head_commit(repo, env)

    # 3
    status = run_git(["status", "--porcelain"], cwd=repo, env=env)
    if status.strip():
        raise PublicationAborted(
            "refusing to publish into a dirty working tree; commit or discard first:\n"
            + status.strip()
        )

    with tempfile.TemporaryDirectory(prefix="gitnews-build-") as staging_name:
        staging = Path(staging_name)

        # 4, 5
        for artifact in artifacts:
            write_text(staging / artifact.path, artifact.text)

        # 6
        validate_artifacts(artifacts)

        # 7
        integrity_check(artifacts, manifest, ctx, source_policies=source_policies)

        # 8
        if not has_changes(manifest):
            return TransactionResult(
                committed=False,
                commit=None,
                base_commit=base,
                reason="no changes in this batch",
            )

        # 9
        changed = [
            artifact
            for artifact in artifacts
            if _differs_on_disk(repo / artifact.path, artifact.text)
        ]

        # 10
        if not changed:
            return TransactionResult(
                committed=False,
                commit=None,
                base_commit=base,
                reason="every artifact is byte-identical to the working tree",
            )

        # 11
        for artifact in changed:
            shutil.copyfile(staging / artifact.path, _ensured(repo / artifact.path))

        # 12
        written = tuple(sorted(a.path for a in changed))
        run_git(["add", "--", *written], cwd=repo, env=env)

        # 13
        run_git(["commit", "--no-verify", "-m", message], cwd=repo, env=env)
        commit = head_commit(repo, env)

    return TransactionResult(
        committed=True, commit=commit, base_commit=base, written=written
    )


def _ensured(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _differs_on_disk(path: Path, text: str) -> bool:
    """True when the file is absent or its bytes differ.

    Comparing content rather than trusting the manifest is what keeps ``git add`` from
    staging files whose bytes did not move. An unchanged file re-written with identical
    content produces no diff in Git either -- but it does churn mtimes, and on a large
    repository that turns every status call into a full rehash.
    """
    if not path.is_file():
        return True
    return path.read_text(encoding="utf-8") != text
