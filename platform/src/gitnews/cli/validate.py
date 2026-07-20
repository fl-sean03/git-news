"""``gitnews validate`` -- the publication gate, re-run from outside.

The publisher already refuses to commit an artifact that fails its schema
(:func:`gitnews.publisher.gitio.validate_artifacts`). This runs the same judgement from the
consumer's side, over a repository that is already published, and that is a different and
necessary statement: it is what a fork, a mirror, a CI job on a clone, or anyone who does not
trust the publisher can execute. Guide §26.2 states the target as *zero invalid-schema
commits*, and a target nobody outside the producer can measure is not a target.

So this module deliberately re-derives rather than imports. It reads the public schemas and
the published bytes, and nothing else. If the publisher and this module ever disagree, that
disagreement is the finding.

Beyond per-record schema validation it asserts the four cross-artifact invariants a consumer
can check and JSON Schema cannot express -- each one a case where every individual file is
valid and the repository is still wrong, which is the more dangerous failure because nothing
looks broken.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from gitnews.cli.repo import MANIFEST_BUCKETS, Repository, RepositoryError

__all__ = ["Failure", "Report", "validate_repository"]

#: The marker every Markdown artifact of a fixture build must carry (BUILD_PLAN 2.10). Same
#: string the publisher's integrity check looks for, restated rather than imported for the
#: reason in the module docstring.
FIXTURE_MARKER: Final = "SYNTHETIC DATA"


@dataclass(frozen=True, slots=True)
class Failure:
    """One problem, attributed to the file it is in."""

    path: str
    check: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"check": self.check, "message": self.message, "path": self.path}


@dataclass(slots=True)
class Report:
    """What one validation run found."""

    artifacts: int = 0
    records: int = 0
    failures: list[Failure] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures

    def as_dict(self, *, data_status: str) -> dict[str, Any]:
        return {
            "artifacts": self.artifacts,
            "checks": list(self.checks),
            "command": "validate",
            "data_status": data_status,
            "failures": [f.as_dict() for f in self.failures],
            "ok": self.ok,
            "records": self.records,
        }


def validate_repository(repo: Repository) -> Report:
    """Validate every published artifact, and every invariant that spans two of them."""
    from gitnews.schemas import SchemaValidationError, validate_or_raise

    report = Report()
    artifacts = repo.artifacts()
    report.artifacts = len(artifacts)

    for artifact in artifacts:
        if artifact.schema is None:
            continue
        for index, record in enumerate(artifact.records, start=1):
            report.records += 1
            where = (
                artifact.path if len(artifact.records) == 1 else f"{artifact.path}:{index}"
            )
            try:
                validate_or_raise(record, artifact.schema)
            except SchemaValidationError as exc:
                report.failures.append(
                    Failure(path=where, check=f"schema:{artifact.schema}", message=str(exc))
                )
    if report.artifacts:
        report.checks.append(f"schema — {report.records} record(s)")

    _check_feed_agreement(repo, report)
    _check_summary_paths(repo, report)
    _check_manifests(repo, report)
    _check_fixture_labelling(repo, report)

    return report


def _check_feed_agreement(repo: Repository, report: Report) -> None:
    """``latest.jsonl`` must be ``latest.json``'s events, same content and same order.

    BUILD_PLAN 2.9 requires "identical content and sort order". Both files validate happily
    on their own while disagreeing, and a streaming consumer reading the JSONL would then see
    a different feed from an application reading the JSON -- with no error anywhere.
    """
    if not (repo.exists("latest.json") and repo.exists("latest.jsonl")):
        return
    try:
        events = repo.summaries()
        lines = [r for r in repo.read_jsonl("latest.jsonl") if isinstance(r, dict)]
    except RepositoryError as exc:
        report.failures.append(Failure("latest.jsonl", "feed-agreement", str(exc)))
        return

    if len(events) != len(lines):
        report.failures.append(
            Failure(
                "latest.jsonl",
                "feed-agreement",
                f"latest.json lists {len(events)} event(s), latest.jsonl has {len(lines)} line(s)",
            )
        )
        return
    for index, (from_json, from_lines) in enumerate(zip(events, lines, strict=True), start=1):
        if from_json != from_lines:
            report.failures.append(
                Failure(
                    f"latest.jsonl:{index}",
                    "feed-agreement",
                    f"line {index} is {from_lines.get('id')!r}, but latest.json has "
                    f"{from_json.get('id')!r} in that position",
                )
            )
    report.checks.append("feed-agreement — latest.json and latest.jsonl are the same feed")


def _check_summary_paths(repo: Repository, report: Report) -> None:
    """Every ``path`` in the feed must resolve to a file that is actually there.

    ``path`` exists so a consumer can go from a summary to the full record without
    reconstructing the partition scheme (``latest.schema.json``). A dangling one turns the
    feed's central affordance into a 404, and no schema can catch it because the string is
    perfectly well-formed.
    """
    if not repo.exists("latest.json"):
        return
    checked = 0
    for summary in repo.summaries():
        path = str(summary.get("path", ""))
        if not path or not repo.exists(path):
            report.failures.append(
                Failure(
                    "latest.json",
                    "event-path",
                    f"{summary.get('id')} points at {path!r}, which is not in this repository",
                )
            )
        checked += 1
    report.checks.append(f"event-path — {checked} feed entry(s) resolve")


def _check_manifests(repo: Repository, report: Report) -> None:
    """Manifest arithmetic, and that every id it names has a file.

    ``counts[k] == len(arrays[k])`` because a consumer deciding whether to fetch a batch reads
    the counts alone, and that decision must not be made on a lie. Every named event must
    resolve -- including in ``removed``, which is a window transition and never a deletion, so
    the file it names is still there (ADR-0008).
    """
    known = {path.rsplit("/", 1)[-1].removesuffix(".json") for path in repo.event_paths()}
    updates = repo.updates()
    for update in updates:
        record = update.record
        for bucket in MANIFEST_BUCKETS:
            declared = record.get("counts", {}).get(bucket)
            actual = len(record.get(bucket, ()) or ())
            if declared is None:
                report.failures.append(
                    Failure(update.path, "manifest-counts", f"counts.{bucket} is missing")
                )
            elif int(declared) != actual:
                report.failures.append(
                    Failure(
                        update.path,
                        "manifest-counts",
                        f"counts.{bucket}={declared} but the array holds {actual}",
                    )
                )
            for event_id in record.get(bucket, ()) or ():
                if str(event_id) not in known:
                    report.failures.append(
                        Failure(
                            update.path,
                            "manifest-reference",
                            f"{bucket} names {event_id}, which has no file under events/",
                        )
                    )
    if updates:
        report.checks.append(f"manifest — {len(updates)} batch(es) are internally consistent")


def _check_fixture_labelling(repo: Repository, report: Report) -> None:
    """On a fixture ledger, every record and every Markdown file must say so.

    The single failure mode BUILD_PLAN 2.10 exists to prevent is one unlabelled synthetic
    record reaching a public repository. That is a *consumer-visible* risk, so a consumer must
    be able to check it, which is why this runs here and not only at the publication gate.
    """
    status = repo.data_status()
    if status != "fixture":
        return
    labelled = 0
    for artifact in repo.artifacts():
        for record in artifact.records:
            if isinstance(record, Mapping) and "data_status" in record:
                labelled += 1
                if record["data_status"] != "fixture":
                    report.failures.append(
                        Failure(
                            artifact.path,
                            "fixture-label",
                            f"data_status is {record['data_status']!r} in a ledger whose feed "
                            f"declares 'fixture'",
                        )
                    )
        if artifact.path.endswith(".md") and FIXTURE_MARKER not in artifact.text:
            report.failures.append(
                Failure(
                    artifact.path,
                    "fixture-label",
                    "synthetic Markdown without a synthetic-data banner",
                )
            )
    report.checks.append(f"fixture-label — {labelled} record(s) declare data_status: fixture")

