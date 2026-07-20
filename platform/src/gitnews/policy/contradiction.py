"""Contradiction detection and severity (dev guide §12.4, METHODOLOGY §7).

A contradiction is a source document asserting the negation of a claim. It is recorded as an
evidence edge with ``stance: "contradicts"`` -- never as a separate object, and never by
deleting the supporting edges.

**The invariant this module exists to protect: both sides are preserved, and incompatible
values are never averaged.** If one source says 20 and another says 43, the ledger holds a
claim saying 20, a claim saying 43, and a recorded disagreement between them. It does not
hold 31.5. Averaging incompatible values manufactures a number that no source asserted and
that no source can be held to -- it destroys provenance to produce a figure that looks
settled, which is the exact failure this ledger exists to make impossible. Nothing in this
module writes to a claim; every function returns a report *about* claims.

Severity grades a disagreement into three bands:

============= ================================================================
fundamental   the contradicting evidence independently satisfies a confirmation rule
material      no rule satisfied, but a tier A/B document disagrees from an
              independence group that supports nothing on this claim
minor         everything else -- tier C/D only, or dissent from a group that also
              supports the claim
============= ================================================================

``material`` and ``fundamental`` force ``disputed``. ``minor`` does not: a tier-D aggregator
disagreeing with two independent tier-A confirmations is recorded and visible, but letting it
move the status would hand any low-accountability source a veto over a well-sourced record.

The independence test in ``material`` is what stops an outlet's own correction or hedge from
reading as independent disagreement -- dissent from a group already supporting the claim is
the same party changing its mind, not two parties in conflict.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from gitnews.core import sorted_records, stable_unique
from gitnews.policy.confirmation import (
    CONFIRMING_TIERS,
    ClaimDecision,
    ClaimStatus,
    evaluate_claim,
    is_sensitive,
)
from gitnews.policy.independence import (
    CONTRADICTS,
    SUPPORTS,
    Record,
    groups_of,
    resolve_evidence,
)

__all__ = [
    "DISPUTING_SEVERITIES",
    "SEVERITIES",
    "SEVERITY_ORDER",
    "ClaimOutcome",
    "Severity",
    "Contradiction",
    "ContradictionReport",
    "classify",
    "contradiction_report",
    "forces_dispute",
    "max_severity",
    "resolve_claim",
]

Severity = Literal["minor", "material", "fundamental"]

#: Ascending order of seriousness. The tuple, not a set, because it is compared and rendered.
SEVERITIES: Final[tuple[Severity, ...]] = ("minor", "material", "fundamental")

SEVERITY_ORDER: Final[Mapping[Severity, int]] = {
    "minor": 0,
    "material": 1,
    "fundamental": 2,
}

#: Severities that force ``disputed``. BUILD_PLAN 2.6 / dev guide §12.4.
DISPUTING_SEVERITIES: Final[frozenset[str]] = frozenset({"fundamental", "material"})

#: Claim statuses a contradiction may downgrade. ``refuted`` is already the stronger verdict
#: and ``retracted`` is a governance act -- neither is overwritten by a severity band.
_DOWNGRADABLE: Final[frozenset[str]] = frozenset({"corroborated", "proposed", "verified"})


@dataclass(frozen=True, slots=True)
class Contradiction:
    """A recorded disagreement about one claim, graded.

    Carries both sides. ``supporting_source_ids`` is not redundant with the claim decision:
    a contradiction record read on its own must show what is being contradicted, or it
    documents half of a disagreement.
    """

    claim_id: str
    core: bool
    severity: Severity
    reason: str
    rule: str | None
    contradicting_source_ids: tuple[str, ...]
    contradicting_groups: tuple[str, ...]
    supporting_source_ids: tuple[str, ...]
    supporting_groups: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ClaimOutcome:
    """A claim's final status after severity is applied, with everything that produced it."""

    claim_id: str
    core: bool
    status: ClaimStatus
    rule: str
    reason: str
    decision: ClaimDecision
    contradiction: Contradiction | None


@dataclass(frozen=True, slots=True)
class ContradictionReport:
    """Every contradiction on an event, and what it does to the event's status."""

    contradictions: tuple[Contradiction, ...]
    outcomes: tuple[ClaimOutcome, ...]
    max_severity: Severity | None
    forced_status: str | None
    reason: str


def _tier(source: Record) -> str:
    return str(source.get("reliability_tier", ""))


def _group(source: Record) -> str:
    return str(source.get("independence_group") or "")


def classify(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    decision: ClaimDecision | None = None,
) -> Contradiction | None:
    """Grade the contradicting evidence on ``claim``. ``None`` when nothing contradicts it.

    ``decision`` may be passed to reuse an already-computed ruleset verdict; recomputing it
    would produce the same answer, so the parameter is an optimisation and not a way to
    substitute a different one.
    """
    effective_sensitive = bool(sensitive) or is_sensitive(domains)
    against = resolve_evidence(claim, sources, CONTRADICTS)
    if not against:
        return None

    verdict = decision or evaluate_claim(claim, sources, sensitive=effective_sensitive)
    supporting = resolve_evidence(claim, sources, SUPPORTS)
    supporting_groups = groups_of(supporting)

    contradicting_ids = tuple(
        sorted(stable_unique([str(doc["id"]) for doc in against]))
    )
    contradicting_groups = groups_of(against)

    if verdict.dissent.verified:
        severity: Severity = "fundamental"
        reason = f"contradicting evidence independently satisfies {verdict.dissent.rule}"
    else:
        independent_dissent = sorted_records(
            [
                doc
                for doc in against
                if _tier(doc) in CONFIRMING_TIERS
                and _group(doc)
                and _group(doc) not in supporting_groups
            ],
            key=lambda doc: str(doc["id"]),
        )
        if independent_dissent:
            severity = "material"
            reason = (
                "a tier A/B document disagrees from an independence group that supports "
                "nothing on this claim"
            )
        else:
            severity = "minor"
            reason = (
                "contradicting evidence is tier C/D only, or comes from an independence "
                "group that also supports the claim"
            )

    return Contradiction(
        claim_id=str(claim.get("id", "")),
        core=claim.get("core") is True,
        severity=severity,
        reason=reason,
        rule=verdict.dissent.rule,
        contradicting_source_ids=contradicting_ids,
        contradicting_groups=contradicting_groups,
        # Every supporting document, not just the subset that satisfied a rule. A record of a
        # disagreement has to show the whole of what is being disagreed with, or a reader
        # cannot weigh the two sides against each other.
        supporting_source_ids=tuple(
            sorted(stable_unique([str(doc["id"]) for doc in supporting]))
        ),
        supporting_groups=supporting_groups,
    )


def resolve_claim(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
) -> ClaimOutcome:
    """The claim's status after the ruleset **and** contradiction severity are applied.

    Severity can only move a status toward ``disputed``. It never produces ``verified``,
    never clears a ``refuted``, and never touches a ``retracted`` claim -- a grading of
    disagreement is not a warrant for belief.
    """
    effective_sensitive = bool(sensitive) or is_sensitive(domains)
    decision = evaluate_claim(
        claim, sources, sensitive=effective_sensitive, human_approved=human_approved
    )
    contradiction = classify(
        claim, sources, sensitive=effective_sensitive, decision=decision
    )

    status: ClaimStatus = decision.status
    rule = decision.rule
    reason = decision.reason

    if (
        contradiction is not None
        and contradiction.severity in DISPUTING_SEVERITIES
        and status in _DOWNGRADABLE
    ):
        status = "disputed"
        rule = f"{decision.rule}+X1"
        reason = (
            f"{decision.reason}; downgraded to disputed by a {contradiction.severity} "
            f"contradiction ({contradiction.reason})"
        )

    return ClaimOutcome(
        claim_id=decision.claim_id,
        core=decision.core,
        status=status,
        rule=rule,
        reason=reason,
        decision=decision,
        contradiction=contradiction,
    )


def max_severity(contradictions: Sequence[Contradiction]) -> Severity | None:
    """The most serious severity present, or ``None`` for an empty sequence."""
    if not contradictions:
        return None
    return max(
        (item.severity for item in contradictions), key=lambda value: SEVERITY_ORDER[value]
    )


def forces_dispute(contradictions: Sequence[Contradiction], *, core_only: bool = True) -> bool:
    """Whether these contradictions force the **event** to ``disputed``.

    ``core_only`` defaults True: event status derives from ``core: true`` claims only
    (METHODOLOGY §5), so a fundamental contradiction about a peripheral detail is recorded
    and visible without unsettling the event. Pass ``core_only=False`` to ask the broader
    question of whether anything on the event is materially contested.
    """
    return any(
        item.severity in DISPUTING_SEVERITIES and (item.core or not core_only)
        for item in contradictions
    )


def contradiction_report(
    event: Record,
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
) -> ContradictionReport:
    """Every contradiction on ``event``, each claim's resolved status, and the consequence.

    ``event`` is read and never written. The report is a separate object precisely so that
    applying policy cannot quietly rewrite the evidence it was applied to -- the caller
    decides what, if anything, to persist.
    """
    effective_sensitive = bool(sensitive) or is_sensitive(domains)
    sources = event.get("sources", ())

    claims = sorted_records(
        list(event.get("claims", ())), key=lambda claim: str(claim.get("id", ""))
    )
    outcomes = tuple(
        resolve_claim(
            claim, sources, sensitive=effective_sensitive, human_approved=human_approved
        )
        for claim in claims
    )
    contradictions = tuple(
        outcome.contradiction for outcome in outcomes if outcome.contradiction is not None
    )

    worst = max_severity(contradictions)
    disputed = forces_dispute(contradictions)

    if not contradictions:
        reason = "no contradicting evidence on any claim"
    elif disputed:
        reason = f"a {worst} contradiction stands against a core claim"
    else:
        reason = (
            f"contradictions present (most serious: {worst}) but none is material or worse "
            "on a core claim"
        )

    return ContradictionReport(
        contradictions=contradictions,
        outcomes=outcomes,
        max_severity=worst,
        forced_status="disputed" if disputed else None,
        reason=reason,
    )
