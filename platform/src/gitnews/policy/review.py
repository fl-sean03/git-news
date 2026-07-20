"""Human-review triggers (dev guide §15.1).

Nine predicates. Each answers one question: *is this a decision the automated pipeline should
not be making alone?* Every one of them **flags**. None of them approves, blocks, or changes
a status -- there is deliberately no function in this module that returns "approved", because
a review queue whose entries can be cleared by the same code that filled it is not review.
Approval enters the system exactly once, as ``human_reviewed`` on a claim, and only rule R4
in :mod:`gitnews.policy.confirmation` reads it.

The triggers are drawn along nine distinct failure modes rather than nine thresholds on the
same axis, so that a record can only slip through by being unremarkable in every dimension:

============================ ===========================================================
``sensitive_domain``         asymmetric harm -- a false confirmation costs far more than
                             a delayed one (METHODOLOGY §4.1)
``high_importance``          reach -- a wrong item at the top of the feed is seen most
``single_group_confirmation`` manufactured independence -- a confirmation resting on one
                             independence group (METHODOLOGY §6)
``direct_evidence_only``     fabricable evidence -- verification resting solely on R3
``material_contradiction``   unresolved disagreement between credible parties
``retraction_proposed``      an irreversible terminal act (BUILD_PLAN 2.6)
``correction_proposed``      a governance act with an evidence requirement; models may
                             never issue one (METHODOLOGY §9)
``rapid_escalation``         speed outrunning verification
``named_person_exposure``    concentrated harm to an identified individual
============================ ===========================================================

**Provenance of this list.** The dev guide's §15.1 enumeration is not reproduced anywhere in
this repository, so the nine above were derived from the pinned decisions and each cites the
one it follows from. The thresholds are the parts most likely to need calibration against
real volume; they are named constants for that reason.

Time is an input. :func:`review_triggers` requires ``build_time`` rather than reading the
clock, because a trigger that fires depending on when the build ran is not reproducible
(BUILD_PLAN 2.3), and ``rapid_escalation`` is a time comparison.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from gitnews.core import hours_between, sorted_records
from gitnews.policy.confirmation import ClaimDecision
from gitnews.policy.contradiction import DISPUTING_SEVERITIES, Contradiction
from gitnews.policy.independence import Record, event_independent_source_count
from gitnews.policy.status import TERMINAL_STATUSES

__all__ = [
    "CONFIRMED_STATUSES",
    "HIGH_IMPORTANCE_THRESHOLD",
    "PERSONAL_EXPOSURE_CLAIM_TYPES",
    "RAPID_ESCALATION_HOURS",
    "TRIGGER_CODES",
    "ReviewTrigger",
    "requires_review",
    "review_triggers",
]

#: Every trigger code, sorted -- the same order :func:`review_triggers` returns them in.
TRIGGER_CODES: Final[tuple[str, ...]] = (
    "correction_proposed",
    "direct_evidence_only",
    "high_importance",
    "material_contradiction",
    "named_person_exposure",
    "rapid_escalation",
    "retraction_proposed",
    "sensitive_domain",
    "single_group_confirmation",
)

#: Importance at or above which an event is prominent enough that an error in it is a
#: publication-wide error. Set below the top of the range on purpose: a trigger calibrated to
#: fire only on the single most important event of the day would almost never fire.
HIGH_IMPORTANCE_THRESHOLD: Final = 0.85

#: Statuses that assert the core facts cleared the published bar. Both are checked because
#: `resolved` inherits `confirmed`'s assertion and adds finality to it.
CONFIRMED_STATUSES: Final[frozenset[str]] = frozenset({"confirmed", "resolved"})

#: Confirmation reached within this many hours of ``first_seen`` is fast enough that the
#: corroboration probably arrived in one batch from one wave of coverage. Half an hour is
#: six five-minute publication batches (README line 966).
RAPID_ESCALATION_HOURS: Final = 0.5

#: Claim types that assign responsibility to a named party rather than describing an event.
#: These are where a wrong record damages a specific person rather than the record itself.
PERSONAL_EXPOSURE_CLAIM_TYPES: Final[frozenset[str]] = frozenset(
    {"attribution", "causation", "legal_status"}
)


@dataclass(frozen=True, slots=True)
class ReviewTrigger:
    """One reason this record should be looked at by a person.

    ``detail`` carries the measured value, not a restatement of the code. A queue entry
    reading "high_importance" tells a reviewer nothing they did not already know from the
    queue they are working; "importance 0.91 >= 0.85" tells them how far over the line it is.
    """

    code: str
    detail: str


def review_triggers(
    event: Record,
    *,
    build_time: str,
    proposed_status: str | None = None,
    sensitive_domains: Iterable[str] = (),
    contradictions: Sequence[Contradiction] = (),
    claim_decisions: Sequence[ClaimDecision] = (),
    correction_proposed: bool = False,
    retraction_proposed: bool = False,
) -> tuple[ReviewTrigger, ...]:
    """Every trigger this event fires, sorted by code. Empty means nothing flagged it.

    ``proposed_status`` is the status the pipeline is about to publish; it defaults to the
    event's current status. The distinction matters for ``rapid_escalation`` and
    ``retraction_proposed``, which are about a change that has not happened yet -- flagging a
    retraction *after* publishing it would be a log entry, not a review.

    Nothing here reads the event's stored ``independent_source_count``: that field is derived
    and never authored (DATA_MODEL §13), so it is recomputed from the evidence. A trigger that
    could be disabled by editing the number it checks would be worse than no trigger.
    """
    status = str(proposed_status or event.get("status", ""))
    triggers: list[ReviewTrigger] = []

    domains = tuple(sorted_records(list(sensitive_domains), key=str))
    if domains:
        triggers.append(
            ReviewTrigger("sensitive_domain", f"classified as {', '.join(domains)}")
        )

    importance = float(event.get("importance", 0.0) or 0.0)
    if importance >= HIGH_IMPORTANCE_THRESHOLD:
        triggers.append(
            ReviewTrigger(
                "high_importance",
                f"importance {importance} >= {HIGH_IMPORTANCE_THRESHOLD}",
            )
        )

    if status in CONFIRMED_STATUSES:
        groups = event_independent_source_count(event)
        if groups <= 1:
            triggers.append(
                ReviewTrigger(
                    "single_group_confirmation",
                    f"status {status} resting on {groups} independence group(s)",
                )
            )

    r3_only = sorted_records(
        [
            decision.claim_id
            for decision in claim_decisions
            if decision.core and decision.support.rule == "R3"
        ],
        key=str,
    )
    if r3_only:
        triggers.append(
            ReviewTrigger(
                "direct_evidence_only",
                f"core claim(s) verified by R3 alone: {', '.join(r3_only)}",
            )
        )

    disputing = sorted_records(
        [item for item in contradictions if item.severity in DISPUTING_SEVERITIES],
        key=lambda item: item.claim_id,
    )
    if disputing:
        triggers.append(
            ReviewTrigger(
                "material_contradiction",
                "; ".join(
                    f"{item.claim_id}: {item.severity}" for item in disputing
                ),
            )
        )

    if retraction_proposed or status in TERMINAL_STATUSES:
        triggers.append(
            ReviewTrigger(
                "retraction_proposed",
                f"terminal status {status or 'retracted'} proposed"
                if status in TERMINAL_STATUSES
                else "a retraction was proposed",
            )
        )

    if correction_proposed:
        triggers.append(
            ReviewTrigger("correction_proposed", "a correction record is to be emitted")
        )

    first_seen = str(event.get("first_seen", ""))
    if status in CONFIRMED_STATUSES and first_seen:
        age = hours_between(first_seen, build_time)
        if age < RAPID_ESCALATION_HOURS:
            triggers.append(
                ReviewTrigger(
                    "rapid_escalation",
                    f"reached {status} {age:.2f}h after first_seen "
                    f"(< {RAPID_ESCALATION_HOURS}h)",
                )
            )

    people = sorted_records(
        [
            str(entity.get("id", ""))
            for entity in event.get("entities", ())
            if entity.get("type") == "person"
        ],
        key=str,
    )
    exposing = sorted_records(
        [
            str(claim.get("id", ""))
            for claim in event.get("claims", ())
            if claim.get("core") is True
            and str(claim.get("claim_type", "")) in PERSONAL_EXPOSURE_CLAIM_TYPES
        ],
        key=str,
    )
    if people and exposing:
        triggers.append(
            ReviewTrigger(
                "named_person_exposure",
                f"named person(s) {', '.join(people)} on responsibility-assigning claim(s) "
                f"{', '.join(exposing)}",
            )
        )

    return tuple(sorted_records(triggers, key=lambda trigger: trigger.code))


def requires_review(
    event: Record,
    *,
    build_time: str,
    proposed_status: str | None = None,
    sensitive_domains: Iterable[str] = (),
    contradictions: Sequence[Contradiction] = (),
    claim_decisions: Sequence[ClaimDecision] = (),
    correction_proposed: bool = False,
    retraction_proposed: bool = False,
) -> bool:
    """True when at least one trigger fires.

    A convenience over :func:`review_triggers`, kept deliberately thin: callers that act on
    this should still record *which* triggers fired, or the queue loses the only information
    that makes an entry actionable.
    """
    return bool(
        review_triggers(
            event,
            build_time=build_time,
            proposed_status=proposed_status,
            sensitive_domains=sensitive_domains,
            contradictions=contradictions,
            claim_decisions=claim_decisions,
            correction_proposed=correction_proposed,
            retraction_proposed=retraction_proposed,
        )
    )
