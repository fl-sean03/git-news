"""The status machine: every legal edge accepted, every illegal edge rejected.

The transition table is small enough to test exhaustively, so it is tested exhaustively --
all 49 ordered pairs, not a sample. A sampled test on a hand-written graph passes right up
until someone adds the one edge nobody thought to sample.
"""

from __future__ import annotations

import itertools

import pytest

from gitnews.policy.status import (
    ALL_STATUSES,
    LEGAL_TRANSITIONS,
    TERMINAL_STATUSES,
    IllegalTransition,
    UnknownStatus,
    derive_status,
    is_legal_transition,
    is_terminal,
    legal_targets,
    transition,
    validate_status,
)

# BUILD_PLAN 2.6, transcribed independently of the implementation. If this set and
# LEGAL_TRANSITIONS ever disagree, one of them is wrong and the test says which.
EXPECTED_EDGES = {
    ("signal", "developing"),
    ("signal", "dismissed"),
    ("signal", "retracted"),
    ("developing", "confirmed"),
    ("developing", "disputed"),
    ("developing", "retracted"),
    ("confirmed", "disputed"),
    ("confirmed", "resolved"),
    ("confirmed", "retracted"),
    ("disputed", "confirmed"),
    ("disputed", "developing"),
    ("disputed", "resolved"),
    ("disputed", "retracted"),
    ("resolved", "disputed"),
    ("resolved", "retracted"),
}

ALL_PAIRS = list(itertools.product(ALL_STATUSES, repeat=2))
ILLEGAL_PAIRS = [
    pair for pair in ALL_PAIRS if pair not in EXPECTED_EDGES and pair[0] != pair[1]
]


def test_table_matches_the_pinned_contract() -> None:
    actual = {
        (source, target)
        for source, targets in LEGAL_TRANSITIONS.items()
        for target in targets
    }
    assert actual == EXPECTED_EDGES


def test_every_status_is_a_key() -> None:
    assert set(LEGAL_TRANSITIONS) == set(ALL_STATUSES)
    assert len(ALL_STATUSES) == 7


@pytest.mark.parametrize(("current", "target"), sorted(EXPECTED_EDGES))
def test_legal_transition_is_accepted(current: str, target: str) -> None:
    assert is_legal_transition(current, target) is True
    assert transition(current, target) == target


@pytest.mark.parametrize(("current", "target"), ILLEGAL_PAIRS)
def test_illegal_transition_is_rejected(current: str, target: str) -> None:
    assert is_legal_transition(current, target) is False
    with pytest.raises(IllegalTransition) as excinfo:
        transition(current, target)
    assert excinfo.value.current == current
    assert excinfo.value.target == target


def test_illegal_pairs_cover_the_whole_space() -> None:
    # 7*7 pairs = 49; 15 legal edges + 7 identities + 27 illegal.
    assert len(ALL_PAIRS) == 49
    assert len(EXPECTED_EDGES) == 15
    assert len(ILLEGAL_PAIRS) == 27


def test_signal_cannot_jump_to_confirmed() -> None:
    """Confirmation requires having passed through a multi-source state (METHODOLOGY §3)."""
    with pytest.raises(IllegalTransition):
        transition("signal", "confirmed")


@pytest.mark.parametrize("terminal", sorted(TERMINAL_STATUSES))
def test_terminal_states_have_no_outgoing_edges(terminal: str) -> None:
    assert is_terminal(terminal) is True
    assert legal_targets(terminal) == ()
    for target in ALL_STATUSES:
        if target != terminal:
            with pytest.raises(IllegalTransition):
                transition(terminal, target)


def test_retracted_and_dismissed_cannot_reach_each_other() -> None:
    with pytest.raises(IllegalTransition):
        transition("retracted", "dismissed")
    with pytest.raises(IllegalTransition):
        transition("dismissed", "retracted")


def test_non_terminal_states_are_not_terminal() -> None:
    for status in ALL_STATUSES:
        if status not in TERMINAL_STATUSES:
            assert is_terminal(status) is False


@pytest.mark.parametrize("status", ALL_STATUSES)
def test_identity_is_a_noop_not_an_edge(status: str) -> None:
    assert is_legal_transition(status, status) is False
    assert transition(status, status) == status
    with pytest.raises(IllegalTransition):
        transition(status, status, allow_noop=False)


def test_terminal_events_can_be_carried_forward_unchanged() -> None:
    """A retracted event is republished every batch until it leaves the window."""
    assert transition("retracted", "retracted") == "retracted"


@pytest.mark.parametrize("bogus", ["", "CONFIRMED", "verified", "unknown", None, 7])
def test_unknown_status_is_rejected(bogus: object) -> None:
    with pytest.raises(UnknownStatus):
        validate_status(bogus)
    with pytest.raises(IllegalTransition):  # UnknownStatus is an IllegalTransition
        transition("signal", bogus)
    with pytest.raises(IllegalTransition):
        transition(bogus, "signal")


def test_claim_status_vocabulary_is_not_accepted_as_an_event_status() -> None:
    """`verified` is a claim status; conflating the two vocabularies is a real bug class."""
    with pytest.raises(UnknownStatus):
        validate_status("verified")


def test_transition_table_is_immutable() -> None:
    with pytest.raises(TypeError):
        LEGAL_TRANSITIONS["signal"] = ("confirmed",)  # type: ignore[index]


# --- derive_status (METHODOLOGY §5) -------------------------------------------------


def claim(status: str, *, core: bool = True, cid: str = "clm_x") -> dict[str, object]:
    return {"id": cid, "status": status, "core": core}


def test_no_core_claims_is_signal() -> None:
    decision = derive_status([claim("verified", core=False, cid="clm_a")])
    assert decision.status == "signal"
    assert decision.rule == "S3"


def test_empty_claims_is_signal() -> None:
    assert derive_status([]).status == "signal"


def test_all_core_verified_is_confirmed() -> None:
    decision = derive_status([claim("verified", cid="clm_a"), claim("verified", cid="clm_b")])
    assert decision.status == "confirmed"
    assert decision.rule == "S6"
    assert decision.core_claim_ids == ("clm_a", "clm_b")


def test_all_core_verified_and_concluded_is_resolved() -> None:
    assert derive_status([claim("verified")], concluded=True).status == "resolved"


def test_disputed_core_claim_makes_the_event_disputed() -> None:
    decision = derive_status([claim("verified", cid="clm_a"), claim("disputed", cid="clm_b")])
    assert decision.status == "disputed"
    assert decision.rule == "S4"


def test_refuted_core_claim_makes_the_event_disputed() -> None:
    assert derive_status([claim("refuted")]).status == "disputed"


def test_forced_dispute_overrides_full_verification() -> None:
    """Contradiction severity reaches status derivation through this flag."""
    decision = derive_status([claim("verified")], forced_dispute=True)
    assert decision.status == "disputed"
    assert "contradiction" in decision.reason


def test_partial_verification_is_developing_not_confirmed() -> None:
    decision = derive_status([claim("verified", cid="clm_a"), claim("corroborated", cid="clm_b")])
    assert decision.status == "developing"
    assert decision.rule == "S7"


def test_all_proposed_is_signal() -> None:
    decision = derive_status([claim("proposed", cid="clm_a"), claim("proposed", cid="clm_b")])
    assert decision.status == "signal"
    assert decision.rule == "S8"


def test_all_core_retracted_is_retracted() -> None:
    decision = derive_status([claim("retracted", cid="clm_a"), claim("retracted", cid="clm_b")])
    assert decision.status == "retracted"
    assert decision.rule == "S2"


def test_dismissal_outranks_the_evidence() -> None:
    decision = derive_status([claim("verified")], dismissed=True)
    assert decision.status == "dismissed"
    assert decision.rule == "S1"


def test_peripheral_claims_never_move_status() -> None:
    core_only = derive_status([claim("verified", cid="clm_a")])
    with_noise = derive_status(
        [
            claim("verified", cid="clm_a"),
            claim("refuted", core=False, cid="clm_b"),
            claim("proposed", core=False, cid="clm_c"),
        ]
    )
    assert core_only.status == with_noise.status == "confirmed"


def test_derivation_feeds_the_transition_machine() -> None:
    """The two halves compose: derive what the evidence says, then ask if the ledger may move."""
    decision = derive_status([claim("verified")])
    assert transition("developing", decision.status) == "confirmed"
    with pytest.raises(IllegalTransition):
        transition("signal", decision.status)


def test_derived_ids_are_sorted_not_insertion_ordered() -> None:
    decision = derive_status(
        [claim("verified", cid="clm_z"), claim("verified", cid="clm_a")]
    )
    assert decision.core_claim_ids == ("clm_a", "clm_z")
