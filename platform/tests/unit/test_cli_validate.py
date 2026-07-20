"""``gitnews validate``: the publication gate run from the consumer's side.

Each test corrupts one published artifact and asserts the specific check catches it. The
cross-artifact cases matter most: those are the ones where every individual file validates
and the repository is still wrong, which is the more dangerous failure because nothing looks
broken.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from gitnews.cli.repo import Repository
from gitnews.cli.validate import validate_repository

from .test_cli_support import (
    EVT_QUAKE,
    EVT_TRADE,
    bare_ledger,  # noqa: F401 -- imported so pytest sees the fixture
    ledger,  # noqa: F401
)


@pytest.fixture
def clone(ledger: Path, tmp_path: Path) -> Path:
    """A writable copy, so each corruption test starts from a clean ledger."""
    target = tmp_path / "clone"
    shutil.copytree(ledger, target)
    return target


def checks(repo_path: Path) -> set[str]:
    return {f.check for f in validate_repository(Repository(repo_path)).failures}


def test_a_well_formed_ledger_passes_every_check(ledger: Path) -> None:
    report = validate_repository(Repository(ledger))
    assert report.ok
    assert report.failures == []
    assert report.records == 8
    assert len(report.checks) == 5


def test_an_empty_directory_is_not_a_failure(tmp_path: Path) -> None:
    """"No invalid artifact" is true of an empty directory. The renderer is what makes sure
    that cannot be mistaken for a pass over real data."""
    report = validate_repository(Repository(tmp_path))
    assert report.ok
    assert report.artifacts == 0


# -- per-record schema validation ------------------------------------------------------------


def test_a_schema_violation_in_an_event_is_caught(clone: Path) -> None:
    target = clone / "events/2026/07/19/14" / f"{EVT_QUAKE}.json"
    record = json.loads(target.read_text())
    record["importance"] = 5.0
    target.write_text(json.dumps(record))
    assert "schema:event" in checks(clone)


def test_every_failure_is_reported_not_just_the_first(clone: Path) -> None:
    """A schema drift across forty event files should be diagnosable in one run."""
    for path in Repository(clone).event_paths():
        record = json.loads((clone / path).read_text())
        record["status"] = "on fire"
        (clone / path).write_text(json.dumps(record))
    report = validate_repository(Repository(clone))
    assert len(report.failures) == 3


def test_an_invalid_manifest_row_is_caught(clone: Path) -> None:
    target = clone / "updates/2026/07/19/1840.jsonl"
    record = json.loads(target.read_text())
    del record["build_id"]
    target.write_text(json.dumps(record) + "\n")
    assert "schema:update" in checks(clone)


# -- cross-artifact invariants ------------------------------------------------------------------


def test_the_two_feed_files_must_be_the_same_feed(clone: Path) -> None:
    """Both files validate happily while disagreeing, and a streaming consumer would then see
    a different feed from an application reading the JSON -- with no error anywhere."""
    lines = (clone / "latest.jsonl").read_text().splitlines()
    (clone / "latest.jsonl").write_text("\n".join(reversed(lines)) + "\n")
    assert "feed-agreement" in checks(clone)


def test_a_feed_of_the_wrong_length_is_caught(clone: Path) -> None:
    lines = (clone / "latest.jsonl").read_text().splitlines()
    (clone / "latest.jsonl").write_text("\n".join(lines[:-1]) + "\n")
    failures = validate_repository(Repository(clone)).failures
    assert any("latest.jsonl has 2 line(s)" in f.message for f in failures)


def test_a_dangling_event_path_is_caught(clone: Path) -> None:
    """``path`` exists so a consumer can go from summary to record without reconstructing the
    partition scheme. A dangling one turns that into a 404 and no schema can see it."""
    (clone / "events/2026/07/19/14" / f"{EVT_QUAKE}.json").unlink()
    assert "event-path" in checks(clone)


def test_manifest_counts_must_agree_with_their_arrays(clone: Path) -> None:
    """A consumer deciding whether to fetch a batch reads the counts alone; that decision must
    not be made on a lie."""
    target = clone / "updates/2026/07/19/1840.jsonl"
    record = json.loads(target.read_text())
    record["counts"]["added"] = 9
    target.write_text(json.dumps(record) + "\n")
    assert "manifest-counts" in checks(clone)


def test_a_manifest_naming_an_absent_event_is_caught(clone: Path) -> None:
    target = clone / "updates/2026/07/19/1840.jsonl"
    record = json.loads(target.read_text())
    record["added"] = ["evt_01K0A2Z6RMTH7N4J9W8G5A2ZZZ"]
    record["counts"]["added"] = 1
    target.write_text(json.dumps(record) + "\n")
    assert "manifest-reference" in checks(clone)


# -- fixture labelling ---------------------------------------------------------------------------


def test_an_unlabelled_record_in_a_fixture_ledger_is_caught(clone: Path) -> None:
    """The single failure mode BUILD_PLAN 2.10 exists to prevent: one synthetic record
    reaching a public repository without saying it is synthetic."""
    target = clone / "events/2026/07/19/15" / f"{EVT_TRADE}.json"
    record = json.loads(target.read_text())
    record["data_status"] = "live"
    target.write_text(json.dumps(record))
    assert "fixture-label" in checks(clone)


def test_fixture_markdown_without_a_banner_is_caught(clone: Path) -> None:
    (clone / "latest.md").write_text("# Latest\n")
    assert "fixture-label" in checks(clone)


def test_labelling_is_not_checked_on_a_live_ledger(clone: Path) -> None:
    """A live ledger has no synthetic banner to carry, so the check must not fire on it."""
    document = json.loads((clone / "latest.json").read_text())
    document["data_status"] = "live"
    (clone / "latest.json").write_text(json.dumps(document))
    (clone / "latest.md").write_text("# Latest\n")
    assert "fixture-label" not in checks(clone)


# -- reporting ------------------------------------------------------------------------------------


def test_the_report_names_the_file_and_the_check(clone: Path) -> None:
    target = clone / "events/2026/07/19/14" / f"{EVT_QUAKE}.json"
    record = json.loads(target.read_text())
    record["importance"] = 5.0
    target.write_text(json.dumps(record))
    failure = validate_repository(Repository(clone)).failures[0]
    assert failure.path.endswith(f"{EVT_QUAKE}.json")
    assert failure.check == "schema:event"
    assert "importance" in failure.message


def test_the_report_serialises_for_json_output(ledger: Path) -> None:
    payload = validate_repository(Repository(ledger)).as_dict(data_status="fixture")
    assert payload["command"] == "validate"
    assert payload["ok"] is True
    assert payload["data_status"] == "fixture"
    assert json.dumps(payload)  # no non-serialisable objects reach the envelope


def test_validation_works_without_git(bare_ledger: Path) -> None:
    """A consumer who downloaded a tarball must still be able to check what they were given."""
    assert validate_repository(Repository(bare_ledger)).ok
