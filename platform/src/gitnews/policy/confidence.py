"""Claim and event confidence (BUILD_PLAN 2.7, dev guide §12.4, METHODOLOGY §5.1).

Event confidence is pinned:

.. code-block:: text

    confidence = round(0.7 * mean(core claim confidences) + 0.3 * min(core claim confidences), 3)
               = 0.0  when there are no core claims

**Why the minimum is weighted in.** A plain mean lets four strong core claims bury one weak
one: an event resting on a shaky load-bearing fact reads as 0.9 and looks settled. Weighting
the minimum at 0.3 keeps the weakest core claim visible in the published number. An event
whose weakest load-bearing claim is shaky *is* a shaky event, and the number should say so
(dev guide §2.5, §12.4). The mean is still weighted higher because a single weak peripheral-
but-core detail should not erase the strength of everything around it -- the number grades
an event, it does not veto one.

Only ``core: true`` claims count, for the same reason they alone determine status: a
correction to a peripheral detail must not move the event's headline confidence.

**Claim confidence is not pinned anywhere in the contract**, so the model below is a decision
made here. It is built to be interpretable rather than tuned: confidence is anchored to the
ruleset's verdict -- which is the published, auditable thing -- and adjusted by two bounded
terms. The adjustments are small by construction. They are allowed to distinguish two claims
that share a status; they are not allowed to reorder statuses, because that would let a
tuning constant overrule a published rule.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import fsum
from typing import Final

from gitnews.core import clamp, score
from gitnews.policy.confirmation import ClaimStatus
from gitnews.policy.contradiction import (
    ClaimOutcome,
    Severity,
    resolve_claim,
)
from gitnews.policy.independence import Record

__all__ = [
    "BASE_CONFIDENCE",
    "CONTRADICTION_PENALTY",
    "CORROBORATION_STEP",
    "EVENT_MEAN_WEIGHT",
    "EVENT_MIN_WEIGHT",
    "MAX_CORROBORATION_BONUS",
    "ConfidenceBreakdown",
    "claim_confidence",
    "claim_confidence_breakdown",
    "event_confidence",
    "event_confidence_from_claims",
]

#: The pinned event-confidence weights (BUILD_PLAN 2.7). Named constants rather than inline
#: literals so that a change to either is a visible, greppable edit to the published formula.
EVENT_MEAN_WEIGHT: Final = 0.7
EVENT_MIN_WEIGHT: Final = 0.3

#: Base confidence per claim status. The gaps are wide because they encode a difference in
#: *kind*: `verified` means a published rule cleared it, `corroborated` means several sources
#: say it and none of them count, `proposed` means nothing has been evaluated. A model whose
#: bands overlapped would let evidence-quality adjustment simulate a verification.
BASE_CONFIDENCE: Final[Mapping[str, float]] = {
    "verified": 0.90,
    "corroborated": 0.60,
    "disputed": 0.45,
    "proposed": 0.30,
    "refuted": 0.10,
    "retracted": 0.00,
}

#: Added per independence group beyond the first that supports the claim. Small on purpose:
#: the fifth independent confirmation of an already-verified fact adds very little, and a
#: linear reward for source count would recreate the popularity contest the ranking model
#: refuses to be (README line 929).
CORROBORATION_STEP: Final = 0.02
MAX_CORROBORATION_BONUS: Final = 0.08

#: Subtracted by contradiction severity. Applied on top of the status base, not instead of
#: it: `material` and `fundamental` already moved the status to `disputed`, and the penalty
#: then separates two claims that both read `disputed` but are contested to different
#: degrees. `minor` contradictions do not move status at all, so here is the only place a
#: recorded-but-not-status-changing disagreement shows up in a number.
CONTRADICTION_PENALTY: Final[Mapping[str, float]] = {
    "minor": 0.05,
    "material": 0.15,
    "fundamental": 0.30,
}


@dataclass(frozen=True, slots=True)
class ConfidenceBreakdown:
    """A claim confidence with every term that produced it.

    Published scores that cannot be decomposed are assertions. Each field here is one addend,
    so ``base + corroboration_bonus - contradiction_penalty`` reproduces ``value`` up to the
    clamp, and a reader can see which term dominated.
    """

    claim_id: str
    value: float
    status: ClaimStatus
    base: float
    corroboration_bonus: float
    contradiction_penalty: float
    independence_groups: tuple[str, ...]
    severity: Severity | None
    reason: str


def claim_confidence_breakdown(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
    outcome: ClaimOutcome | None = None,
) -> ConfidenceBreakdown:
    """Compute a claim's confidence from its evidence, with the arithmetic exposed.

    ``outcome`` may be supplied to reuse an already-resolved claim rather than re-running the
    ruleset. It must be the outcome for this same claim; passing another claim's outcome
    would produce a confidence for evidence that does not exist.
    """
    resolved = outcome or resolve_claim(
        claim,
        sources,
        sensitive=sensitive,
        domains=domains,
        human_approved=human_approved,
    )

    base = BASE_CONFIDENCE[resolved.status]
    groups = resolved.decision.support.independence_groups
    bonus = min(CORROBORATION_STEP * max(len(groups) - 1, 0), MAX_CORROBORATION_BONUS)

    severity = resolved.contradiction.severity if resolved.contradiction else None
    penalty = CONTRADICTION_PENALTY[severity] if severity else 0.0

    value = clamp(base + bonus - penalty)

    reason = f"status {resolved.status} (base {base})"
    if bonus:
        reason += f"; +{score(bonus)} for {len(groups)} supporting independence groups"
    if penalty:
        reason += f"; -{score(penalty)} for a {severity} contradiction"

    return ConfidenceBreakdown(
        claim_id=resolved.claim_id,
        value=value,
        status=resolved.status,
        base=score(base),
        corroboration_bonus=score(bonus),
        contradiction_penalty=score(penalty),
        independence_groups=groups,
        severity=severity,
        reason=reason,
    )


def claim_confidence(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
    outcome: ClaimOutcome | None = None,
) -> float:
    """A claim's confidence as a published score. See :func:`claim_confidence_breakdown`."""
    return claim_confidence_breakdown(
        claim,
        sources,
        sensitive=sensitive,
        domains=domains,
        human_approved=human_approved,
        outcome=outcome,
    ).value


def event_confidence(core_confidences: Sequence[float]) -> float:
    """``score(0.7 * mean + 0.3 * min)`` over core claim confidences; ``0.0`` when empty.

    ``0.0`` rather than an error or ``None``: an event can legitimately exist before
    extraction has produced anything assertable (a ``signal``), and the honest confidence in
    a set of no load-bearing claims is none at all. ``None`` would push the special case into
    every consumer and out of the schema, where ``confidence`` is a required number.

    Summed with :func:`math.fsum` so the result does not depend on the order the claims
    happened to arrive in -- floating-point addition is not associative, and a published
    score that changes with iteration order breaks the byte-identical rebuild (BUILD_PLAN 2.3).
    """
    values = list(core_confidences)
    if not values:
        return 0.0
    mean = fsum(values) / len(values)
    return score(EVENT_MEAN_WEIGHT * mean + EVENT_MIN_WEIGHT * min(values))


def event_confidence_from_claims(claims: Iterable[Record]) -> float:
    """:func:`event_confidence` over the ``core: true`` claims of an event."""
    return event_confidence(
        [float(claim.get("confidence", 0.0)) for claim in claims if claim.get("core") is True]
    )
