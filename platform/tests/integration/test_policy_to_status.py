"""policy -> event status, across the corpus and the eight-step timeline (guide §23.2).

The policy package decides what the ledger *asserts*. Its unit tests check each rule against
hand-built evidence. What they cannot check is whether the statuses actually stored in the
corpus -- the ones the golden artifacts publish and the end-to-end proof replays -- are the
statuses the ruleset derives from the evidence beside them.

If they are not, every downstream test is measuring a ledger that contradicts its own
published methodology, and it would do so while passing.
"""

from __future__ import annotations

import pytest

from gitnews.policy import (
    LEGAL_TRANSITIONS,
    IllegalTransition,
    derive_status,
    event_confidence_from_claims,
    event_independent_source_count,
    evaluate_claim,
    is_legal_transition,
    transition,
)
from gitnews.store import ScenarioTimeline

from .ledger import corpus_store, scenario_timeline


@pytest.fixture(scope="module")
def timeline() -> ScenarioTimeline:
    return scenario_timeline()


def test_every_stored_status_is_derivable_from_its_own_claims() -> None:
    """The corpus asserts nothing the ruleset would not.

    ``dismissed`` and ``resolved`` are editorial inputs the evidence cannot show
    (``derive_status`` says so), so an event in either state is checked only for the
    weaker property that the ruleset does not positively contradict it.
    """
    for event in corpus_store().list_events():
        stored = str(event["status"])
        dismissed = stored == "dismissed"
        concluded = stored == "resolved"
        derived = derive_status(
            event["claims"], dismissed=dismissed, concluded=concluded
        )
        assert derived.status == stored, (
            f"{event['id']}: stored {stored!r} but rule {derived.rule} derives "
            f"{derived.status!r} -- {derived.reason}"
        )
        assert derived.rule, "a status without a rule is an assertion of authority"


def test_every_stored_claim_status_is_derivable_from_its_evidence() -> None:
    """Claim status must follow ruleset v1 over the sources the event actually carries.

    ``human_reviewed`` claims are exempt from the *upward* direction only: R4 is an
    approval the evidence cannot show. Everything else must clear R1-R3 on its own.

    Every mismatch is collected before asserting. A corpus defect reported one claim per
    run turns a five-claim problem into five investigations.
    """
    mismatches: list[str] = []
    for event in corpus_store().list_events():
        sources = event["sources"]
        for claim in event["claims"]:
            if claim.get("human_reviewed"):
                continue
            decision = evaluate_claim(claim, sources)
            if decision.status != str(claim["status"]):
                mismatches.append(
                    f"{event['id']}/{claim['id']} (core={claim['core']}): stored "
                    f"{claim['status']!r} but {decision.rule} derives "
                    f"{decision.status!r} -- {decision.reason}"
                )
    assert not mismatches, "\n".join(mismatches)


def test_stored_event_confidence_equals_the_published_formula() -> None:
    """``0.7 * mean(core) + 0.3 * min(core)`` (BUILD_PLAN 2.7).

    Printed next to every headline in the feed, so a drift here is a number the product
    displays and cannot defend.
    """
    for event in corpus_store().list_events():
        assert event_confidence_from_claims(event["claims"]) == event["confidence"], (
            f"{event['id']}: stored confidence {event['confidence']}"
        )


def test_stored_independent_source_count_equals_the_published_definition() -> None:
    """The number the README's trust argument rests on (line 416)."""
    for event in corpus_store().list_events():
        assert event_independent_source_count(event) == event["independent_source_count"]


def test_every_scenario_transition_is_legal(timeline: ScenarioTimeline) -> None:
    """Replaying the eight scenarios never walks an edge the state machine forbids.

    Checked against the *previous published state* of each event rather than against the
    scenario's declaration, because a timeline that quietly jumped ``signal -> confirmed``
    would still satisfy every per-step assertion in the corpus.
    """
    current: dict[str, str] = {}
    # Events a previously published event declared it was splitting into, mapped to the
    # status that parent held at the moment of the split.
    inherited: dict[str, str] = {}

    for step, _store in timeline.replay():
        for event in step.events:
            event_id = str(event["id"])
            target = str(event["status"])
            previous = current.get(event_id)
            if previous is None and event_id in inherited:
                # A split child is not a new discovery. It carries the parent's evidence
                # across by construction, so requiring it to re-enter at `signal` would
                # discard confidence the evidence still supports -- the split changed the
                # scope of the record, not what is known. What it may not do is come out
                # of the split stronger than the event it came from: that would let a
                # split manufacture confirmation, which is the one thing this exemption
                # must not permit.
                parent_status = inherited[event_id]
                rank = ("signal", "developing", "confirmed", "resolved")
                if target in rank and parent_status in rank:
                    assert rank.index(target) <= rank.index(parent_status), (
                        f"{step.filename}: {event_id} leaves the split as {target!r} from a "
                        f"parent that was only {parent_status!r}; a split cannot strengthen "
                        f"a record"
                    )
            elif previous is None:
                assert target in ("signal", "developing"), (
                    f"{step.filename}: {event_id} enters the ledger as {target!r}; a new "
                    f"event has no prior evidence to justify anything stronger"
                )
            elif previous != target:
                # Identity is deliberately not an edge in the graph: `transition` treats a
                # re-derivation that lands where it started as a no-op, and a step that
                # rewrites an event without moving its status is the ordinary case.
                assert is_legal_transition(previous, target), (
                    f"{step.filename}: {event_id} moves {previous!r} -> {target!r}, "
                    f"which is not in the pinned transition graph"
                )
                transition(previous, target, allow_noop=False)
            current[event_id] = target
            for child in event.get("split_into") or ():
                inherited.setdefault(str(child), target)


def test_terminal_states_are_never_left(timeline: ScenarioTimeline) -> None:
    """``retracted`` and ``dismissed`` are terminal (BUILD_PLAN 2.6).

    A ledger that could un-retract would make retraction advisory rather than final, and
    the correction record would stop being the permanent thing the README promises.
    """
    seen: dict[str, str] = {}
    for step, _store in timeline.replay():
        for event in step.events:
            event_id = str(event["id"])
            previous = seen.get(event_id)
            if previous in ("retracted", "dismissed"):
                assert str(event["status"]) == previous, (
                    f"{step.filename}: {event_id} left terminal state {previous!r}"
                )
            seen[event_id] = str(event["status"])


def test_the_transition_graph_matches_the_pinned_contract() -> None:
    """BUILD_PLAN 2.6, restated. Reachability is the property, not the table's shape."""
    assert LEGAL_TRANSITIONS["signal"] == ("developing", "dismissed", "retracted")
    assert LEGAL_TRANSITIONS["retracted"] == ()
    assert LEGAL_TRANSITIONS["dismissed"] == ()
    with pytest.raises(IllegalTransition):
        transition("signal", "confirmed")
    with pytest.raises(IllegalTransition):
        transition("retracted", "developing")


def test_a_retracted_event_stays_in_the_ledger() -> None:
    """Retraction is a status, not a deletion (ADR-0008, README 'History over overwrite')."""
    retracted = [
        event for event in corpus_store().list_events() if event["status"] == "retracted"
    ]
    assert retracted, "the corpus must exercise retraction"
    for event in retracted:
        assert event["claims"], "a retracted event keeps its claims"
        assert event["sources"], "a retracted event keeps its sources"
        assert "retracted" not in event, "ADR-0008: there is no boolean retracted field"
