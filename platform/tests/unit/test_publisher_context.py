"""The build context: the publisher's only source of time and identity.

Validation is asserted here rather than trusted, because every failure mode of this class is
silent. A malformed ``build_time`` does not crash a build; it stamps four hundred artifacts
with a value no consumer can parse.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from gitnews.core import InvalidIdentifier, InvalidTimestamp
from gitnews.publisher.context import BuildContext, build_context

from .test_publisher_support import BUILD_ID, BUILD_TIME, context


def test_context_is_frozen() -> None:
    """A build_time mutated halfway through would produce artifacts that disagree about when
    they were published, and every one of them would still validate."""
    with pytest.raises((AttributeError, TypeError)):
        context().build_time = "2026-01-01T00:00:00Z"  # type: ignore[misc]


@pytest.mark.parametrize(
    "bad",
    [
        "2026-07-19T19:00:00.123Z",  # fractional seconds
        "2026-07-19T19:00:00+00:00",  # offset instead of Z
        "2026-07-19 19:00:00Z",  # space separator
        "2026-02-30T00:00:00Z",  # not a real calendar instant
        "",
    ],
)
def test_a_non_canonical_build_time_is_rejected_at_construction(bad: str) -> None:
    with pytest.raises(InvalidTimestamp):
        BuildContext(build_time=bad, build_id=BUILD_ID)


@pytest.mark.parametrize(
    "bad",
    ["bld_short", "evt_01K0A2Z6RMTH7N4J9W8G5A2M8X", "01K0A2Z6RMTH7N4J9W8G5A2M8X", ""],
)
def test_a_build_id_that_is_not_a_bld_ulid_is_rejected(bad: str) -> None:
    with pytest.raises(InvalidIdentifier):
        BuildContext(build_time=BUILD_TIME, build_id=bad)


def test_data_status_is_closed() -> None:
    with pytest.raises(ValueError, match="data_status"):
        context(data_status="synthetic")


def test_schema_version_is_frozen() -> None:
    """A context claiming a version this build cannot produce must fail, not be accepted."""
    with pytest.raises(ValueError, match="frozen"):
        context(schema_version="0.2.0")


def test_update_id_is_derived_from_the_build_id() -> None:
    """One build produces at most one manifest, so the two are the same event in two
    namespaces. Deriving it keeps entropy -- non-reproducible by definition -- out of the
    publisher (BUILD_PLAN 2.3)."""
    ctx = context()
    assert ctx.update_id == "upd_" + BUILD_ID.split("_", 1)[1]
    assert ctx.update_id == context().update_id


def test_minute_stamp_truncates_rather_than_rounds() -> None:
    """A commit must not claim to have happened after the instant it describes."""
    assert context(build_time="2026-07-19T18:40:59Z").minute_stamp == "2026-07-19T18:40Z"
    assert context(build_time="2026-07-19T18:40:00Z").minute_stamp == "2026-07-19T18:40Z"


def test_partition_paths_come_from_the_build_time() -> None:
    ctx = context(build_time="2026-01-05T04:07:00Z")
    assert ctx.update_path == "updates/2026/01/05/0407.jsonl"
    assert ctx.date == "2026-01-05"
    assert ctx.month == "2026-01"


def test_provenance_records_the_build_that_wrote_the_record() -> None:
    block = context().provenance()
    assert block == {
        "build_id": BUILD_ID,
        "code_version": "0.1.0",
        "ruleset_version": "v1",
        "schema_version": "0.1.0",
    }


def test_provenance_omits_model_when_none_contributed() -> None:
    """Recording a model that was not used would be a false attestation."""
    assert "model" not in context().provenance()
    assert "prompt_version" not in context().provenance()


def test_provenance_carries_model_attribution_forward() -> None:
    """A deterministic republish of model-extracted content must not drop the attribution --
    that is what makes the blast radius of a discovered model weakness queryable."""
    block = context().provenance({"model": "extractor-x", "prompt_version": "p3"})
    assert block["model"] == "extractor-x"
    assert block["prompt_version"] == "p3"


def test_the_context_model_overrides_a_carried_one() -> None:
    block = context(model="extractor-y").provenance({"model": "extractor-x"})
    assert block["model"] == "extractor-y"


def test_build_context_helper_accepts_a_bare_ulid() -> None:
    ctx = build_context(BUILD_TIME, "01K0A2Z6RMTH7N4J9W8G5A2M8X")
    assert ctx.build_id == BUILD_ID
    with pytest.raises(ValueError, match="not a ULID"):
        build_context(BUILD_TIME, "nope")


def test_the_publisher_package_contains_no_clock_and_no_entropy() -> None:
    """Guide §16.2 as a property of the source, not a habit.

    ``datetime.now()`` anywhere in this package makes two builds of one snapshot differ, and
    the failure is invisible until someone diffs two repositories. The adversarial suite greps
    for this too; it is asserted here so the owning package fails first.
    """
    forbidden_modules = {"random", "secrets", "uuid"}
    forbidden_attrs = {"now", "today", "utcnow", "time", "monotonic", "urandom"}

    package = pathlib.Path(__file__).resolve().parents[2] / "src" / "gitnews" / "publisher"
    offences: list[str] = []
    for path in sorted(package.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden_modules:
                        offences.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if (node.module or "").split(".")[0] in forbidden_modules:
                    offences.append(f"{path.name}:{node.lineno} imports from {node.module}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in forbidden_attrs:
                    offences.append(f"{path.name}:{node.lineno} calls .{node.func.attr}()")
    assert offences == []
