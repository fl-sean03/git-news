"""Editorial policy -- the layer that decides truth *state* (dev guide §12, §15).

Everything else in the platform moves data. This package decides what the ledger asserts:
whether a claim is verified, whether an event is confirmed or disputed, and whether a person
should look at it before any of that is published.

Three properties are non-negotiable here, enforced by the shape of the API rather than by
convention:

**Conservative.** Every ambiguity resolves toward *not* asserting. Unresolvable evidence is
dropped rather than credited; a sensitive-domain classification can only raise the bar and
never lower it; contradiction severity can move a status toward ``disputed`` and never away
from it; a retracted claim is never re-derived back into belief.

**Explicit.** No rule is implicit in control flow. The transition graph, the four confirmation
rules, the sensitive domains, the severity bands, the confidence constants, and the nine review
triggers are each a named module-level object that can be read without reading the code that
consumes it.

**Auditable.** No function returns a bare verdict. Each returns the outcome *and* the rule that
produced it, together with the evidence the rule was applied to (dev guide §15.3). A published
``status: "verified"`` that cannot say which of R1-R4 cleared it is an assertion of authority,
and this ledger trades in provenance instead (README line 917).

Layering is strictly one-way -- ``independence`` -> ``confirmation`` -> ``contradiction`` ->
``confidence``, with ``status`` and ``review`` above them. :mod:`~gitnews.policy.independence`
counts corroboration in independence groups, never in documents.
:mod:`~gitnews.policy.confirmation` applies ruleset v1. :mod:`~gitnews.policy.contradiction`
grades disagreement and may downgrade a status. :mod:`~gitnews.policy.confidence` turns
verdicts into scores. :mod:`~gitnews.policy.status` holds the state machine.
:mod:`~gitnews.policy.review` flags what a person should see, and approves nothing.
"""

from __future__ import annotations

from gitnews.policy.confidence import (
    BASE_CONFIDENCE,
    CONTRADICTION_PENALTY,
    ConfidenceBreakdown,
    claim_confidence,
    claim_confidence_breakdown,
    event_confidence,
    event_confidence_from_claims,
)
from gitnews.policy.confirmation import (
    CONFIRMING_TIERS,
    R2_MIN_GROUPS,
    RULE_IDS,
    RULESET_VERSION,
    SENSITIVE_DOMAINS,
    SENSITIVE_R2_MIN_GROUPS,
    ClaimDecision,
    ConfirmationDecision,
    RuleEvaluation,
    evaluate,
    evaluate_claim,
    is_sensitive,
    min_independence_groups,
)
from gitnews.policy.contradiction import (
    DISPUTING_SEVERITIES,
    SEVERITIES,
    SEVERITY_ORDER,
    ClaimOutcome,
    Contradiction,
    ContradictionReport,
    classify,
    contradiction_report,
    forces_dispute,
    max_severity,
    resolve_claim,
)
from gitnews.policy.independence import (
    CONTRADICTS,
    STANCES,
    SUPPORTS,
    dangling_evidence_source_ids,
    event_independent_source_count,
    evidence_source_ids,
    groups_of,
    independent_source_count,
    index_sources,
    resolve_evidence,
)
from gitnews.policy.review import (
    HIGH_IMPORTANCE_THRESHOLD,
    RAPID_ESCALATION_HOURS,
    TRIGGER_CODES,
    ReviewTrigger,
    requires_review,
    review_triggers,
)
from gitnews.policy.status import (
    ALL_STATUSES,
    LEGAL_TRANSITIONS,
    TERMINAL_STATUSES,
    IllegalTransition,
    StatusDecision,
    UnknownStatus,
    derive_status,
    is_legal_transition,
    is_terminal,
    legal_targets,
    transition,
    validate_status,
)

__all__ = [
    "ALL_STATUSES",
    "BASE_CONFIDENCE",
    "CONFIRMING_TIERS",
    "CONTRADICTION_PENALTY",
    "CONTRADICTS",
    "DISPUTING_SEVERITIES",
    "HIGH_IMPORTANCE_THRESHOLD",
    "LEGAL_TRANSITIONS",
    "R2_MIN_GROUPS",
    "RAPID_ESCALATION_HOURS",
    "RULESET_VERSION",
    "RULE_IDS",
    "SENSITIVE_DOMAINS",
    "SENSITIVE_R2_MIN_GROUPS",
    "SEVERITIES",
    "SEVERITY_ORDER",
    "STANCES",
    "SUPPORTS",
    "TERMINAL_STATUSES",
    "TRIGGER_CODES",
    "ClaimDecision",
    "ClaimOutcome",
    "ConfidenceBreakdown",
    "ConfirmationDecision",
    "Contradiction",
    "ContradictionReport",
    "IllegalTransition",
    "ReviewTrigger",
    "RuleEvaluation",
    "StatusDecision",
    "UnknownStatus",
    "claim_confidence",
    "claim_confidence_breakdown",
    "classify",
    "contradiction_report",
    "dangling_evidence_source_ids",
    "derive_status",
    "evaluate",
    "evaluate_claim",
    "event_confidence",
    "event_confidence_from_claims",
    "event_independent_source_count",
    "evidence_source_ids",
    "forces_dispute",
    "groups_of",
    "independent_source_count",
    "index_sources",
    "is_legal_transition",
    "is_sensitive",
    "is_terminal",
    "legal_targets",
    "max_severity",
    "min_independence_groups",
    "requires_review",
    "resolve_claim",
    "resolve_evidence",
    "review_triggers",
    "transition",
    "validate_status",
]
