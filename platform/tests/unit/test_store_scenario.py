"""ScenarioStep parsing and ScenarioTimeline replay, on a synthetic timeline.

The timeline built here has the ten required names and nothing else interesting: it
exists to test the replay machinery, not the corpus. What the real ten scenarios actually
demonstrate is asserted in ``test_store_corpus.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from gitnews.core import content_hash
from gitnews.schemas import SCHEMA_VERSION, SchemaValidationError
from gitnews.store import SCENARIO_NAMES, FixtureIntegrityError, ScenarioStep, ScenarioTimeline

STEM = "01K0A2Z6RMTH7N4J9W8G5A2"
PUB = f"pub_{STEM}V01"
SRC = f"src_{STEM}V02"
EVT = f"evt_{STEM}V03"
CLM = f"clm_{STEM}V04"
BLD = f"bld_{STEM}V05"

TIMES = tuple(f"2026-07-19T{n + 9:02d}:00:00Z" for n in range(1, len(SCENARIO_NAMES) + 1))


def _publisher() -> dict[str, Any]:
    return {
        "access_method": "rss",
        "country": "XA",
        "homepage": "https://vpb.example/",
        "id": PUB,
        "independence_group": "valdenia-public-broadcasting",
        "last_policy_review": TIMES[0],
        "name": "Valdenia Public Broadcasting",
        "ownership_group": "valdenia-public-broadcasting",
        "reliability_tier": "A",
    }


def _document() -> dict[str, Any]:
    url = "https://vpb.example/report"
    return {
        "canonical_url": url,
        "connector_version": "rss-0.1.0",
        "content_hash": content_hash("body"),
        "data_status": "fixture",
        "fetched_url": url,
        "id": SRC,
        "independence_group": "valdenia-public-broadcasting",
        "language": "en",
        "license": "CC-BY-4.0",
        "normalized_text_hash": content_hash("body"),
        "parse_status": "ok",
        "paywalled": False,
        "published_at": TIMES[0],
        "publisher_id": PUB,
        "publisher_name": "Valdenia Public Broadcasting",
        "quotation_limit": 300,
        "redistribution": "quote_limited",
        "reliability_tier": "A",
        "retrieved_at": TIMES[0],
        "robots_state": "allowed",
        "schema_version": SCHEMA_VERSION,
        "source_type": "primary_reporting",
        "title": "Report",
        "url": url,
    }


def _event(version: int, published_at: str, **overrides: Any) -> dict[str, Any]:
    doc = _document()
    embedded = {
        field: doc[field]
        for field in (
            "content_hash", "id", "independence_group", "language", "published_at",
            "publisher_id", "publisher_name", "reliability_tier", "retrieved_at",
            "source_type", "title", "url",
        )
    }
    record: dict[str, Any] = {
        "claims": [
            {
                "claim_type": "occurrence",
                "confidence": 0.8,
                "core": True,
                "evidence": [{"source_id": SRC, "stance": "supports"}],
                "extractor_version": "claims-0.1.0",
                "first_seen": TIMES[0],
                "human_reviewed": False,
                "id": CLM,
                "last_evaluated": published_at,
                "ruleset_version": "v1",
                "status": "corroborated",
                "text": "Something happened in Valdenia.",
            }
        ],
        "confidence": 0.8,
        "data_status": "fixture",
        "entities": [],
        "first_seen": TIMES[0],
        "headline": "Something happened in Valdenia",
        "id": EVT,
        "importance": 0.4,
        "independent_source_count": 1,
        "last_updated": published_at,
        "locations": ["XA"],
        "provenance": {
            "build_id": BLD,
            "code_version": "0.1.0",
            "ruleset_version": "v1",
            "schema_version": SCHEMA_VERSION,
        },
        "schema_version": SCHEMA_VERSION,
        "sources": [embedded],
        "status": "developing",
        "summary": "A synthetic development, used only to exercise the timeline.",
        "topics": ["world"],
        "version": version,
    }
    record.update(overrides)
    return record


def _step(index: int, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "build_id": BLD,
        "corrections": [],
        "data_status": "fixture",
        "events": [_event(index, TIMES[index - 1])],
        "expected_change_types": {EVT: "added" if index == 1 else "modified"},
        "name": SCENARIO_NAMES[index - 1],
        "published_at": TIMES[index - 1],
        "removed": [],
        "schema_version": SCHEMA_VERSION,
        "step": index,
        "summary": f"Synthetic step {index}.",
    }
    payload.update(overrides)
    return payload


def _write_timeline(root: Path, steps: list[dict[str, Any]] | None = None) -> Path:
    steps = steps if steps is not None else [_step(i) for i in range(1, len(SCENARIO_NAMES) + 1)]
    (root / "registry").mkdir(parents=True, exist_ok=True)
    (root / "registry" / "publishers.json").write_text(
        json.dumps(
            {
                "data_status": "fixture",
                "generated_at": TIMES[0],
                "publishers": [_publisher()],
                "schema_version": SCHEMA_VERSION,
            }
        ),
        encoding="utf-8",
    )
    (root / "source_documents").mkdir(exist_ok=True)
    (root / "source_documents" / "one.json").write_text(
        json.dumps(_document()), encoding="utf-8"
    )
    (root / "scenarios").mkdir(exist_ok=True)
    for payload in steps:
        name = f"{payload['step']:02d}_{payload['name']}.json"
        (root / "scenarios" / name).write_text(json.dumps(payload), encoding="utf-8")
    return root


# -- ScenarioStep ------------------------------------------------------------------------


def test_a_well_formed_step_parses() -> None:
    step = ScenarioStep.from_json(_step(1))
    assert step.step == 1
    assert step.name == "added"
    assert step.filename == "01_added.json"
    assert step.expected_change_types == {EVT: "added"}
    assert step.removed == ()


def test_a_step_missing_a_required_key_is_rejected() -> None:
    payload = _step(1)
    del payload["published_at"]
    with pytest.raises(FixtureIntegrityError, match="malformed scenario step"):
        ScenarioStep.from_json(payload)


def test_a_step_not_labelled_fixture_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="data_status"):
        ScenarioStep.from_json(_step(1, data_status="live"))


def test_a_step_with_a_non_canonical_timestamp_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="malformed scenario step"):
        ScenarioStep.from_json(_step(1, published_at="2026-07-19T14:00:00.123Z"))


def test_a_change_type_outside_the_frozen_vocabulary_is_rejected() -> None:
    """The ten values in common.defs.json are the whole vocabulary (BUILD_PLAN §2.5).

    ``removed`` in particular is *not* one of them: it is a window transition, not a
    statement that anything about the event changed.
    """
    with pytest.raises(FixtureIntegrityError, match="not in the frozen ChangeType"):
        ScenarioStep.from_json(_step(1, expected_change_types={EVT: "removed"}))


def test_a_declared_change_with_no_written_state_is_rejected() -> None:
    other = f"evt_{STEM}V09"
    with pytest.raises(FixtureIntegrityError, match="the step writes no state"):
        ScenarioStep.from_json(_step(1, expected_change_types={EVT: "added", other: "modified"}))


def test_a_written_state_with_no_declared_change_is_rejected() -> None:
    with pytest.raises(FixtureIntegrityError, match="declares no change type"):
        ScenarioStep.from_json(_step(1, expected_change_types={}))


def test_a_schema_invalid_event_inside_a_step_is_rejected() -> None:
    with pytest.raises(SchemaValidationError):
        ScenarioStep.from_json(_step(1, events=[_event(1, TIMES[0], status="nonsense")]))


# -- ScenarioTimeline --------------------------------------------------------------------


def test_the_timeline_loads_every_step_in_order(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    assert tuple(s.name for s in timeline.steps) == SCENARIO_NAMES
    assert [s.step for s in timeline.steps] == list(range(1, len(SCENARIO_NAMES) + 1))


def test_the_base_state_has_documents_but_no_events(tmp_path: Path) -> None:
    """Step 01 must add to an empty feed, not to one that already has the answer."""
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    assert timeline.base.list_events() == []
    assert len(timeline.base.list_source_documents()) == 1
    assert len(timeline.base.list_publishers()) == 1


def test_replay_yields_one_store_per_step(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    replayed = list(timeline.replay())
    assert len(replayed) == len(SCENARIO_NAMES)
    for index, (step, store) in enumerate(replayed, start=1):
        assert step.step == index
        assert store.get_event(EVT)["version"] == index
        assert len(store.event_versions(EVT)) == index


def test_replay_does_not_mutate_earlier_states(tmp_path: Path) -> None:
    """Every intermediate state stays readable, which is what an e2e diff test needs."""
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    stores = [store for _step, store in timeline.replay()]
    assert [s.get_event(EVT)["version"] for s in stores] == list(
        range(1, len(SCENARIO_NAMES) + 1)
    )


def test_state_at_matches_replay(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    replayed = [store for _step, store in timeline.replay()]
    for index, expected in enumerate(replayed, start=1):
        assert timeline.state_at(index).list_events() == expected.list_events()


def test_state_at_zero_is_the_empty_ledger(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    assert timeline.state_at(0).list_events() == []


def test_state_at_out_of_range_is_rejected(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    with pytest.raises(FixtureIntegrityError, match="outside the timeline"):
        timeline.state_at(len(SCENARIO_NAMES) + 1)


def test_final_state_is_the_last_replay_state(tmp_path: Path) -> None:
    timeline = ScenarioTimeline.from_directory(_write_timeline(tmp_path))
    assert timeline.final_state().get_event(EVT)["version"] == len(SCENARIO_NAMES)


def test_a_missing_scenario_is_rejected(tmp_path: Path) -> None:
    """A nine-step timeline would still pass every assertion it happened to contain."""
    steps = [_step(i) for i in range(1, len(SCENARIO_NAMES) + 1)]
    _write_timeline(tmp_path, steps)
    (tmp_path / "scenarios" / "05_retracted.json").unlink()
    with pytest.raises(FixtureIntegrityError, match="the ten scenarios"):
        ScenarioTimeline.from_directory(tmp_path)


def test_a_renamed_scenario_is_rejected(tmp_path: Path) -> None:
    steps = [_step(i) for i in range(1, len(SCENARIO_NAMES) + 1)]
    steps[4]["name"] = "withdrawn"
    _write_timeline(tmp_path, steps)
    with pytest.raises(FixtureIntegrityError, match="the ten scenarios"):
        ScenarioTimeline.from_directory(tmp_path)


def test_a_filename_that_disagrees_with_its_contents_is_rejected(tmp_path: Path) -> None:
    _write_timeline(tmp_path)
    payload = _step(5)
    payload["step"] = 6
    (tmp_path / "scenarios" / "05_retracted.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    with pytest.raises(FixtureIntegrityError, match="belongs in"):
        ScenarioTimeline.from_directory(tmp_path)


def test_an_unparseable_scenario_filename_is_rejected(tmp_path: Path) -> None:
    _write_timeline(tmp_path)
    (tmp_path / "scenarios" / "extra.json").write_text(json.dumps(_step(1)), encoding="utf-8")
    with pytest.raises(FixtureIntegrityError, match="NN_name.json"):
        ScenarioTimeline.from_directory(tmp_path)


def test_a_timeline_that_goes_backwards_in_time_is_rejected(tmp_path: Path) -> None:
    steps = [_step(i) for i in range(1, len(SCENARIO_NAMES) + 1)]
    steps[3]["published_at"] = TIMES[0]
    _write_timeline(tmp_path, steps)
    with pytest.raises(FixtureIntegrityError, match="strictly increase"):
        ScenarioTimeline.from_directory(tmp_path)


def test_a_missing_scenario_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FixtureIntegrityError, match="no scenario directory"):
        ScenarioTimeline.from_directory(tmp_path)
