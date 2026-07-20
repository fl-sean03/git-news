"""The event status machine (BUILD_PLAN 2.6, dev guide §12.2).

Status is the one field in the ledger that asserts something about the world rather than
about the record, so it is the one field that gets a machine instead of an assignment.
The graph below is the whole of it -- an edge that is not in :data:`LEGAL_TRANSITIONS` does
not exist, and attempting it raises rather than resolving to something plausible.

Four properties are load-bearing:

**``signal`` cannot reach ``confirmed`` directly.** Confirmation means corroboration, and
corroboration means the event passed through a state in which more than one source was
known. A direct edge would mean the ruleset was evaluated against a single document.

**``disputed`` is neither terminal nor one-way.** Disagreement resolves. An event returning
from ``disputed`` to ``confirmed`` keeps its history, so a consumer can see it was contested.

**``resolved`` reopens only to ``disputed``.** A concluded story that turns out to be
contested becomes contested again; it does not quietly return to ``developing``.

**``retracted`` and ``dismissed`` are terminal and mean different things.** ``dismissed``
says the system should never have opened the event; ``retracted`` says it was right to open
it and its content is now withdrawn. Neither deletes anything.

:func:`derive_status` implements METHODOLOGY §5: event status is a function of ``core: true``
claims only. The derivation and the graph are separate on purpose -- the derivation says what
the evidence now supports, the graph says whether the ledger is allowed to move there. When
they disagree the build fails, which is the intended outcome: a status that arrived by an
impossible route is a bug in the pipeline, not a fact about the world.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, Literal, TypeAlias

from gitnews.core import stable_unique

__all__ = [
    "ALL_STATUSES",
    "LEGAL_TRANSITIONS",
    "STATUS_RULES",
    "TERMINAL_STATUSES",
    "EventStatus",
    "IllegalTransition",
    "StatusDecision",
    "UnknownStatus",
    "derive_status",
    "is_legal_transition",
    "is_terminal",
    "legal_targets",
    "transition",
    "validate_status",
]

Record: TypeAlias = Mapping[str, Any]

EventStatus = Literal[
    "signal", "developing", "confirmed", "disputed", "resolved", "retracted", "dismissed"
]

#: Every event status, sorted. Sorted rather than lifecycle-ordered because this tuple is
#: iterated in error messages and tests, where a stable rendering matters more than
#: narrative order; the lifecycle is expressed by :data:`LEGAL_TRANSITIONS`.
ALL_STATUSES: Final[tuple[EventStatus, ...]] = (
    "confirmed",
    "developing",
    "dismissed",
    "disputed",
    "resolved",
    "retracted",
    "signal",
)

#: The complete transition graph from BUILD_PLAN 2.6. Targets are stored sorted so that a
#: rejection message renders identically on every machine and in every process.
#:
#: Read as a closed enumeration, not a default: an empty tuple means terminal, and a status
#: absent from a value tuple is unreachable from that key. There is no wildcard.
LEGAL_TRANSITIONS: Final[Mapping[EventStatus, tuple[EventStatus, ...]]] = MappingProxyType(
    {
        "signal": ("developing", "dismissed", "retracted"),
        "developing": ("confirmed", "disputed", "retracted"),
        "confirmed": ("disputed", "resolved", "retracted"),
        "disputed": ("confirmed", "developing", "resolved", "retracted"),
        "resolved": ("disputed", "retracted"),
        "retracted": (),
        "dismissed": (),
    }
)

#: States with no outgoing edges. A terminal event is never deleted -- its file stays, and it
#: leaves the active window on the normal schedule (METHODOLOGY §3).
TERMINAL_STATUSES: Final[frozenset[str]] = frozenset({"dismissed", "retracted"})


class IllegalTransition(ValueError):
    """Raised when a status change is not an edge in :data:`LEGAL_TRANSITIONS`.

    Carries ``current`` and ``target`` so a caller can report the attempted edge without
    parsing the message.
    """

    def __init__(self, current: str, target: str, detail: str) -> None:
        self.current = current
        self.target = target
        super().__init__(detail)


class UnknownStatus(IllegalTransition):
    """Raised when a status string is outside the published vocabulary.

    A subclass of :class:`IllegalTransition` because a transition to a status that does not
    exist is an illegal transition, and a caller guarding the machine should not have to
    catch two exception types to guard it completely.
    """

    def __init__(self, value: object) -> None:
        detail = f"unknown event status {value!r}; expected one of {', '.join(ALL_STATUSES)}"
        super().__init__(str(value), str(value), detail)


def validate_status(value: object) -> EventStatus:
    """Return ``value`` if it is a published event status, else raise :class:`UnknownStatus`."""
    if not isinstance(value, str) or value not in LEGAL_TRANSITIONS:
        raise UnknownStatus(value)
    return value  # type: ignore[return-value]


def is_terminal(status: object) -> bool:
    """True for ``retracted`` and ``dismissed``."""
    return validate_status(status) in TERMINAL_STATUSES


def legal_targets(current: object) -> tuple[EventStatus, ...]:
    """The statuses reachable from ``current`` in one step, sorted. Empty when terminal."""
    return LEGAL_TRANSITIONS[validate_status(current)]


def is_legal_transition(current: object, target: object) -> bool:
    """True when ``current -> target`` is an edge in the graph.

    Strictly the table: identity is **not** an edge. A no-op re-derivation is handled by
    :func:`transition`, which is a different question -- "may the ledger move here" versus
    "did anything move at all".
    """
    return validate_status(target) in LEGAL_TRANSITIONS[validate_status(current)]


def transition(
    current: object, target: object, *, allow_noop: bool = True
) -> EventStatus:
    """Apply a status change, or raise :class:`IllegalTransition`.

    ``allow_noop`` defaults to True because re-evaluating an unchanged event is the ordinary
    case, not an exception: the ruleset runs against every event in every batch and usually
    returns the status the event already has. If that raised, no confirmed event could ever
    be republished, and terminal events -- which stay terminal by definition -- could not be
    carried forward at all. Pass ``allow_noop=False`` where a real state change is required
    and standing still is the bug.
    """
    current_status = validate_status(current)
    target_status = validate_status(target)

    if current_status == target_status:
        if allow_noop:
            return target_status
        raise IllegalTransition(
            current_status,
            target_status,
            f"{current_status!r} -> {target_status!r} is a no-op and a change was required",
        )

    if target_status not in LEGAL_TRANSITIONS[current_status]:
        allowed = LEGAL_TRANSITIONS[current_status]
        permitted = ", ".join(allowed) if allowed else "nothing: this state is terminal"
        raise IllegalTransition(
            current_status,
            target_status,
            f"illegal status transition {current_status!r} -> {target_status!r}; "
            f"{current_status!r} may become {permitted}",
        )
    return target_status


@dataclass(frozen=True, slots=True)
class StatusDecision:
    """A derived status together with the rule that produced it.

    Every decision in this package is auditable (dev guide §15.3): the outcome alone is not
    a decision, it is the residue of one. ``rule`` identifies the row of METHODOLOGY §5 that
    fired, so a published status can be re-derived and checked against the evidence.
    """

    status: EventStatus
    rule: str
    reason: str
    core_claim_ids: tuple[str, ...] = ()
    core_claim_statuses: tuple[str, ...] = ()
    considered: tuple[str, ...] = ()


#: METHODOLOGY §5 rule identifiers, in evaluation order. First match wins; the order is the
#: policy. ``S1`` before ``S3`` means an explicitly dismissed signal is dismissed even if its
#: claims would otherwise read as confirmed -- an editorial judgement that the event should
#: not exist outranks the arithmetic of the claims inside it.
STATUS_RULES: Final[tuple[str, ...]] = ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8")


def derive_status(
    claims: Sequence[Record],
    *,
    dismissed: bool = False,
    concluded: bool = False,
    forced_dispute: bool = False,
) -> StatusDecision:
    """Derive event status from ``core: true`` claims (METHODOLOGY §5).

    Peripheral claims are ignored entirely. That is the whole purpose of the ``core`` flag:
    an event about an earthquake stops being that event if the earthquake claim falls, and
    does not stop being that event if a claim about school closures is corrected.

    ``dismissed`` and ``concluded`` are inputs rather than derivations because neither is
    visible in the evidence. "This signal never described a real development" and "this
    development has reached a stable conclusion" are editorial judgements; the ruleset can
    see that claims are verified but not that the story is over.

    ``forced_dispute`` is supplied by :mod:`gitnews.policy.contradiction`, which owns
    contradiction severity. Passing it in rather than importing keeps the dependency one-way.

    The result is a *derivation*, not an applied change. Feed it to :func:`transition` with
    the event's current status to find out whether the ledger may actually move there.
    """
    core = [claim for claim in claims if claim.get("core") is True]
    core_ids = tuple(sorted(stable_unique([str(claim.get("id", "")) for claim in core])))
    statuses = tuple(sorted(stable_unique([str(claim.get("status", "")) for claim in core])))

    def decide(status: EventStatus, rule: str, reason: str) -> StatusDecision:
        return StatusDecision(
            status=status,
            rule=rule,
            reason=reason,
            core_claim_ids=core_ids,
            core_claim_statuses=statuses,
            considered=STATUS_RULES,
        )

    if dismissed:
        return decide("dismissed", "S1", "the signal did not describe a real development")

    if core and all(claim.get("status") == "retracted" for claim in core):
        return decide("retracted", "S2", "every core claim has been retracted")

    if not core:
        return decide("signal", "S3", "no core claims exist yet")

    if forced_dispute or any(
        claim.get("status") in ("disputed", "refuted") for claim in core
    ):
        reason = (
            "a material or fundamental contradiction stands against a core claim"
            if forced_dispute
            else "a core claim is disputed or refuted"
        )
        return decide("disputed", "S4", reason)

    if all(claim.get("status") == "verified" for claim in core):
        if concluded:
            return decide("resolved", "S5", "every core claim is verified and the development concluded")
        return decide("confirmed", "S6", "every core claim is verified")

    if any(claim.get("status") in ("verified", "corroborated") for claim in core):
        # Partial verification is deliberately NOT `confirmed`. `confirmed` asserts that the
        # core facts met the published threshold; one core claim short of that is exactly the
        # state `developing` exists to name.
        return decide("developing", "S7", "core claims are corroborated but not all verified")

    return decide("signal", "S8", "core claims exist but none has been evaluated past `proposed`")
