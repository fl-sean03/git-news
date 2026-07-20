"""Corrections: store -> classification -> ``corrections/YYYY-MM.jsonl`` (guide §23.2).

*"Corrections never silently overwrite history"* (README line 430) is the product's fifth
principle and the one with the most moving parts: a correction has to change the event, mark
the batch with ``!``, append a normalized record to the month's file, and never be rewritten
by a later build. Four subsystems, and the failure mode of each is silence.

The most dangerous of the four is re-classification. A correction is published once, but it
stays in the store forever; a publisher that keeps seeing it keeps calling its event
``corrected``, and the event is rewritten on every batch for the rest of its life.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gitnews.schemas import validate_or_raise
from gitnews.store import ScenarioTimeline

from .ledger import (
    GOLDEN_BUILD_ID,
    GOLDEN_BUILD_TIME,
    corpus_store,
    git,
    init_repo,
    publish_state,
    scenario_timeline,
)

CORRECTION_ID = "cor_01K0A2Z6RMTH7N4J9W8G5A2X01"
CORRECTIONS_PATH = "corrections/2026-07.jsonl"


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


def rows(repo: Path, path: str = CORRECTIONS_PATH) -> list[dict]:
    target = repo / path
    if not target.is_file():
        return []
    return [
        json.loads(line)
        for line in target.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_the_corpus_carries_a_correction() -> None:
    """Without one, every assertion below would pass vacuously."""
    corrections = corpus_store().list_corrections()
    assert [str(c["id"]) for c in corrections] == [CORRECTION_ID]


def test_a_correction_appears_in_the_batch_that_publishes_it(
    tmp_path: Path, timeline: ScenarioTimeline
) -> None:
    """Step 04 writes the record, marks the event ``corrected``, and carries ``!1``."""
    repo = init_repo(tmp_path / "ledger")
    seen_at: list[int] = []
    for index, (step, store) in enumerate(timeline.replay(), start=1):
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        if result.manifest["corrected"]:
            seen_at.append(index)
            assert step.name == "corrected"
            assert CORRECTIONS_PATH in result.written
            assert result.subject and "!1" in result.subject.split()

    assert seen_at == [4], (
        "the correction should be classified exactly once, at the step that publishes it; "
        f"it fired at steps {seen_at}"
    )


def test_a_published_correction_is_never_reclassified(
    tmp_path: Path, timeline: ScenarioTimeline
) -> None:
    """The store keeps the correction forever; the ledger must report it once.

    Otherwise the corrected event is rewritten on every batch for the rest of its life and
    ``corrected`` stops meaning "this was corrected just now".
    """
    repo = init_repo(tmp_path / "ledger")
    for step, store in timeline.replay():
        publish_state(store, repo, build_time=step.published_at, build_id=step.build_id)

    final = publish_state(
        corpus_store(),
        repo,
        build_time="2026-07-19T19:00:00Z",
        build_id=GOLDEN_BUILD_ID,
    )
    assert not final.manifest.get("corrected"), final.manifest["corrected"]


def test_the_month_file_is_append_only_across_the_replay(
    tmp_path: Path, timeline: ScenarioTimeline
) -> None:
    """Rows only ever grow, and existing rows never change.

    Checked row by row rather than by length. A build that rewrote the file with the same
    number of different rows would pass a length check and would have silently rewritten
    history in the one artifact whose purpose is that history is not rewritten.
    """
    repo = init_repo(tmp_path / "ledger")
    previous: list[dict] = []
    for step, store in timeline.replay():
        publish_state(store, repo, build_time=step.published_at, build_id=step.build_id)
        current = rows(repo)
        assert current[: len(previous)] == previous, (
            f"{step.filename} rewrote already-published correction rows"
        )
        previous = current
    assert [row["id"] for row in previous] == [CORRECTION_ID]


def test_the_correction_record_validates_and_points_at_a_real_claim(
    tmp_path: Path,
) -> None:
    repo = init_repo(tmp_path / "ledger")
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    published = rows(repo)
    assert published, "the corrections file should not be empty"

    events = {str(e["id"]): e for e in corpus_store().list_events()}
    for row in published:
        validate_or_raise(row, "correction")
        assert row["data_status"] == "fixture"
        event = events[row["event_id"]]
        if row.get("claim_id") is not None:
            assert row["claim_id"] in {str(c["id"]) for c in event["claims"]}


def test_the_correction_preserves_the_superseded_value(tmp_path: Path) -> None:
    """A correction that did not say what the old value was would not be auditable.

    README line 430: the current file reflects the latest state, the history preserves the
    previous one, and the normalized record is what lets a consumer see the change without
    walking the history.
    """
    repo = init_repo(tmp_path / "ledger")
    publish_state(
        corpus_store(), repo, build_time=GOLDEN_BUILD_TIME, build_id=GOLDEN_BUILD_ID
    )
    row = rows(repo)[0]
    assert row["previous_value"] != row["corrected_value"]
    assert row["reason"]


def test_corrected_event_is_visibly_marked_in_the_human_feed(tmp_path: Path) -> None:
    """``latest.md`` must show a correction, not merely encode it in JSON.

    Half the product's audience reads the Markdown. A correction visible only to a parser
    is a correction the people it concerns will not see (guide §17.4).
    """
    repo = init_repo(tmp_path / "ledger")
    timeline = scenario_timeline()
    for step, store in timeline.replay():
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        if step.name == "corrected":
            assert result.manifest["corrected"]
            assert "**CORRECTED**" in (repo / "latest.md").read_text(encoding="utf-8")
            return
    raise AssertionError("the corrected step never ran")


def test_the_history_of_the_corrected_event_is_walkable(
    tmp_path: Path, timeline: ScenarioTimeline
) -> None:
    """``git log -p -- events/...`` recovers the pre-correction state (README line 613).

    The correction record says what changed; Git says what the file said before. Both have
    to work, because the record is normalized and the file is the canonical event.
    """
    repo = init_repo(tmp_path / "ledger")
    corrected_event = None
    for step, store in timeline.replay():
        result = publish_state(
            store, repo, build_time=step.published_at, build_id=step.build_id
        )
        if result.manifest["corrected"]:
            corrected_event = result.manifest["corrected"][0]

    assert corrected_event is not None
    path = next(
        line
        for line in git(repo, "ls-files").splitlines()
        if line.startswith("events/") and corrected_event in line
    )
    revisions = [
        line for line in git(repo, "log", "--format=%H", "--", path).splitlines() if line
    ]
    assert len(revisions) > 1, "a corrected event must have more than one committed state"

    states = [
        json.loads(git(repo, "show", f"{revision}:{path}")) for revision in revisions
    ]
    assert len({json.dumps(state, sort_keys=True) for state in states}) == len(states), (
        "two committed revisions of the event are byte-identical; a commit rewrote the "
        "file without changing it"
    )
