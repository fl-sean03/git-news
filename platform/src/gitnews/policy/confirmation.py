"""Confirmation ruleset v1 (BUILD_PLAN 2.7, dev guide §12.3, METHODOLOGY §4).

A claim becomes ``verified`` when **any** of four rules holds:

===== ==========================================================================
R1    at least one ``official_primary`` source from a tier ``A`` publisher
R2    at least two sources in **distinct** independence groups, all tier A or B
R3    at least one ``direct_evidence`` source **plus** one independent tier A/B source
R4    human review approval under documented policy
===== ==========================================================================

Four sensitive domains -- ``conflict``, ``elections``, ``mass_casualty``,
``criminal_allegation`` -- raise the bar: R1, or R2 with **three** distinct groups, or R4.
**R3 alone is never sufficient there.** Direct evidence is imagery, sensor readings, a
document: the category most cheaply fabricated and most confidently misread, in precisely
the four domains where fabrication is most likely to be attempted. The asymmetry is the
point -- a false confirmation in these domains costs far more than a delayed one.

Every function here returns a decision object, never a bare boolean. Dev guide §15.3: a
decision is the rule plus the evidence that satisfied it. ``True`` is a residue, not a
decision, and a ledger that publishes ``status: "verified"`` without saying which rule fired
is asking to be trusted rather than audited -- the opposite of the product (README line 917).

Only edges with the stance being evaluated count. Tier C may corroborate a narrative but
satisfies no rule; tier D is signal only (DATA_MODEL §12.5).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from gitnews.core import sorted_records, stable_unique
from gitnews.policy.independence import (
    CONTRADICTS,
    SUPPORTS,
    Record,
    Stance,
    groups_of,
    resolve_evidence,
)

__all__ = [
    "CLAIM_RULES",
    "CONFIRMING_TIERS",
    "R2_MIN_GROUPS",
    "RULE_IDS",
    "RULESET_VERSION",
    "SENSITIVE_DOMAINS",
    "SENSITIVE_R2_MIN_GROUPS",
    "ClaimDecision",
    "ClaimStatus",
    "ConfirmationDecision",
    "RuleEvaluation",
    "RuleId",
    "evaluate",
    "evaluate_claim",
    "is_sensitive",
    "min_independence_groups",
]

#: Stamped into ``provenance.ruleset_version`` on every event judged under these rules
#: (METHODOLOGY §4.3). Changing a threshold produces a new version and does not retroactively
#: restate old events, so a consumer comparing two events can always tell which rules each
#: was judged under.
RULESET_VERSION: Final = "confirmation-v1"

RuleId = Literal["R1", "R2", "R3", "R4"]

#: Evaluation order. First satisfied rule wins, and the order is stable, so two builds over
#: the same evidence attribute the same claim to the same rule. R1 precedes R2 because an
#: official primary document is a stronger warrant than two independent retellings of it.
RULE_IDS: Final[tuple[RuleId, ...]] = ("R1", "R2", "R3", "R4")

#: Tiers that can satisfy a rule. C corroborates but never confirms; D is signal only.
CONFIRMING_TIERS: Final[frozenset[str]] = frozenset({"A", "B"})

R2_MIN_GROUPS: Final = 2
SENSITIVE_R2_MIN_GROUPS: Final = 3

#: Domains carrying asymmetric harm (METHODOLOGY §4.1). Sensitivity is **not** a stored field
#: in schema 0.1.0 -- it is determined in the policy layer and passed in, which means a
#: consumer reading an event file cannot presently see that a stricter bar was applied. That
#: is a real gap in an otherwise auditable chain and a v0.2 candidate (DATA_MODEL §6 note).
#: Until the field exists, callers classify; this module does not guess.
SENSITIVE_DOMAINS: Final[frozenset[str]] = frozenset(
    {"conflict", "criminal_allegation", "elections", "mass_casualty"}
)

ClaimStatus = Literal[
    "proposed", "corroborated", "verified", "disputed", "refuted", "retracted"
]

#: Claim-status rule identifiers (METHODOLOGY §7), in evaluation order. First match wins, and
#: ``C0`` is first so that a governance act -- retraction -- outranks anything the evidence
#: still says.
CLAIM_RULES: Final[tuple[str, ...]] = ("C0", "C1", "C2", "C3", "C4", "C5")


def is_sensitive(domains: Iterable[str]) -> bool:
    """True when any supplied domain is one of the four sensitive domains.

    Unknown domain strings are ignored rather than rejected: a caller experimenting with a
    finer classification should not be able to accidentally *lower* the bar by passing a
    name this ruleset does not recognise.
    """
    return any(domain in SENSITIVE_DOMAINS for domain in domains)


def min_independence_groups(sensitive: bool) -> int:
    """Distinct independence groups R2 requires: 3 in a sensitive domain, otherwise 2."""
    return SENSITIVE_R2_MIN_GROUPS if sensitive else R2_MIN_GROUPS


@dataclass(frozen=True, slots=True)
class RuleEvaluation:
    """One rule, evaluated: whether it fired and exactly what it looked at.

    Recorded for rules that did **not** fire as well as the one that did. Knowing that R2
    saw two tier-A documents in a single independence group is what lets a reader see why a
    well-sourced-looking claim is still unverified -- the absence of a confirmation is as
    much a decision as its presence.
    """

    rule: RuleId
    satisfied: bool
    reason: str
    source_ids: tuple[str, ...] = ()
    independence_groups: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ConfirmationDecision:
    """The ruleset's verdict on one stance of one claim.

    ``source_ids`` and ``independence_groups`` carry the evidence that satisfied ``rule`` --
    all of it, not a minimal witness. A minimal witness would be smaller and would answer a
    different question: a reader auditing a confirmation wants to see the documents the rule
    was applied to, not the cheapest subset that happens to clear it.
    """

    stance: Stance
    sensitive: bool
    verified: bool
    rule: RuleId | None
    reason: str
    source_ids: tuple[str, ...]
    independence_groups: tuple[str, ...]
    evaluations: tuple[RuleEvaluation, ...]
    ruleset_version: str = RULESET_VERSION


@dataclass(frozen=True, slots=True)
class ClaimDecision:
    """A claim's derived status, with the full ruleset verdict for both stances.

    Both stances are retained even when one is empty. Contradicting evidence that satisfied
    no rule still happened, and discarding it because it did not change the outcome would
    delete the record of a disagreement the ledger promises to make visible (README line 400).
    """

    claim_id: str
    core: bool
    status: ClaimStatus
    rule: str
    reason: str
    sensitive: bool
    support: ConfirmationDecision
    dissent: ConfirmationDecision
    ruleset_version: str = RULESET_VERSION


def _tier(source: Record) -> str:
    return str(source.get("reliability_tier", ""))


def _source_type(source: Record) -> str:
    return str(source.get("source_type", ""))


def _group(source: Record) -> str:
    return str(source.get("independence_group") or "")


def _ids(sources: Iterable[Record]) -> tuple[str, ...]:
    return tuple(sorted(stable_unique([str(source["id"]) for source in sources])))


def _evaluate_r1(documents: Sequence[Record]) -> RuleEvaluation:
    matches = [
        doc for doc in documents if _source_type(doc) == "official_primary" and _tier(doc) == "A"
    ]
    if matches:
        return RuleEvaluation(
            rule="R1",
            satisfied=True,
            reason="an official_primary document from a tier A publisher",
            source_ids=_ids(matches),
            independence_groups=groups_of(matches),
        )
    return RuleEvaluation(
        rule="R1",
        satisfied=False,
        reason="no official_primary document from a tier A publisher",
    )


def _evaluate_r2(documents: Sequence[Record], sensitive: bool) -> RuleEvaluation:
    qualifying = [doc for doc in documents if _tier(doc) in CONFIRMING_TIERS]
    groups = groups_of(qualifying)
    required = min_independence_groups(sensitive)
    if len(groups) >= required:
        return RuleEvaluation(
            rule="R2",
            satisfied=True,
            reason=(
                f"{len(groups)} distinct independence groups among tier A/B documents "
                f"(>= {required} required)"
            ),
            source_ids=_ids(qualifying),
            independence_groups=groups,
        )
    return RuleEvaluation(
        rule="R2",
        satisfied=False,
        reason=(
            f"{len(groups)} distinct independence group(s) among tier A/B documents; "
            f"{required} required"
            + (" in a sensitive domain" if sensitive else "")
        ),
        source_ids=_ids(qualifying),
        independence_groups=groups,
    )


def _evaluate_r3(documents: Sequence[Record], sensitive: bool) -> RuleEvaluation:
    if sensitive:
        # Not "R3 failed to find evidence" but "R3 does not apply here". Reported as its own
        # reason so an audit can distinguish a missing document from a refused rule.
        return RuleEvaluation(
            rule="R3",
            satisfied=False,
            reason="R3 is never sufficient in a sensitive domain (METHODOLOGY §4.1)",
        )

    direct = sorted_records(
        [doc for doc in documents if _source_type(doc) == "direct_evidence"],
        key=lambda doc: str(doc["id"]),
    )
    corroborators = sorted_records(
        [doc for doc in documents if _tier(doc) in CONFIRMING_TIERS],
        key=lambda doc: str(doc["id"]),
    )

    for evidence in direct:
        for corroborator in corroborators:
            # "Independent" must mean independent *of the direct evidence*, otherwise one
            # document could satisfy both halves of R3 and the rule would assert nothing that
            # R1 or R2 does not already assert.
            if _group(corroborator) and _group(corroborator) != _group(evidence):
                pair = (evidence, corroborator)
                return RuleEvaluation(
                    rule="R3",
                    satisfied=True,
                    reason=(
                        "a direct_evidence document plus an independent tier A/B document "
                        "in a different independence group"
                    ),
                    source_ids=_ids(pair),
                    independence_groups=groups_of(pair),
                )

    if not direct:
        reason = "no direct_evidence document"
    elif not corroborators:
        reason = "a direct_evidence document but no tier A/B corroboration"
    else:
        reason = (
            "a direct_evidence document and tier A/B corroboration, but not in distinct "
            "independence groups"
        )
    return RuleEvaluation(
        rule="R3",
        satisfied=False,
        reason=reason,
        source_ids=_ids(direct + corroborators),
        independence_groups=groups_of(direct + corroborators),
    )


def _evaluate_r4(human_approved: bool, stance: Stance) -> RuleEvaluation:
    if stance != SUPPORTS:
        # A reviewer approving a claim approved the claim, not its negation. Letting the same
        # flag satisfy R4 on the contradicting side would turn one approval into a self-
        # cancelling dispute.
        return RuleEvaluation(
            rule="R4",
            satisfied=False,
            reason="human approval attaches to the claim, not to evidence against it",
        )
    if human_approved:
        return RuleEvaluation(
            rule="R4", satisfied=True, reason="approved under documented human review"
        )
    return RuleEvaluation(rule="R4", satisfied=False, reason="no human review approval recorded")


def evaluate(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    stance: Stance = SUPPORTS,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
) -> ConfirmationDecision:
    """Apply ruleset v1 to one stance of ``claim`` and return the full decision.

    ``sensitive`` may be given directly or derived from ``domains``; whichever indicates
    sensitivity wins. Sensitivity can only ever *raise* the bar here -- there is no argument
    that lowers it, so a caller that gets the classification wrong in the permissive
    direction fails safe rather than confirming something it should have held.

    ``human_approved`` defaults to the claim's own ``human_reviewed`` flag. Passing it
    explicitly covers callers holding an out-of-band approval record that has not yet been
    written back to the claim.
    """
    effective_sensitive = bool(sensitive) or is_sensitive(domains)
    approved = (
        bool(claim.get("human_reviewed", False)) if human_approved is None else bool(human_approved)
    )
    documents = resolve_evidence(claim, sources, stance)

    evaluations = (
        _evaluate_r1(documents),
        _evaluate_r2(documents, effective_sensitive),
        _evaluate_r3(documents, effective_sensitive),
        _evaluate_r4(approved, stance),
    )

    for evaluation in evaluations:
        if evaluation.satisfied:
            return ConfirmationDecision(
                stance=stance,
                sensitive=effective_sensitive,
                verified=True,
                rule=evaluation.rule,
                reason=evaluation.reason,
                source_ids=evaluation.source_ids,
                independence_groups=evaluation.independence_groups,
                evaluations=evaluations,
            )

    return ConfirmationDecision(
        stance=stance,
        sensitive=effective_sensitive,
        verified=False,
        rule=None,
        reason=(
            "no confirmation rule is satisfied"
            + (" under the sensitive-domain bar" if effective_sensitive else "")
        ),
        source_ids=_ids(documents),
        independence_groups=groups_of(documents),
        evaluations=evaluations,
    )


def evaluate_claim(
    claim: Record,
    sources: Iterable[Record] | Mapping[str, Record],
    *,
    sensitive: bool = False,
    domains: Iterable[str] = (),
    human_approved: bool | None = None,
) -> ClaimDecision:
    """Derive a claim's status from evidence on both stances (METHODOLOGY §7).

    Contradicting evidence is judged by the **same** ruleset as supporting evidence. A lower
    bar for disagreement would let one low-tier outlet destabilize a well-sourced record; a
    higher bar would let a well-sourced error stand.

    This function knows nothing about contradiction *severity*. It answers only "does each
    side independently satisfy a published rule". :mod:`gitnews.policy.contradiction` layers
    severity on top and may downgrade the result toward ``disputed``; it can never upgrade
    it. Keeping the two apart is what keeps the dependency acyclic and keeps the question
    "did the ruleset clear this" answerable on its own.
    """
    effective_sensitive = bool(sensitive) or is_sensitive(domains)
    claim_id = str(claim.get("id", ""))
    core = claim.get("core") is True

    support = evaluate(
        claim,
        sources,
        stance=SUPPORTS,
        sensitive=effective_sensitive,
        human_approved=human_approved,
    )
    dissent = evaluate(
        claim, sources, stance=CONTRADICTS, sensitive=effective_sensitive, human_approved=False
    )

    def decide(status: ClaimStatus, rule: str, reason: str) -> ClaimDecision:
        return ClaimDecision(
            claim_id=claim_id,
            core=core,
            status=status,
            rule=rule,
            reason=reason,
            sensitive=effective_sensitive,
            support=support,
            dissent=dissent,
        )

    if claim.get("status") == "retracted":
        # A withdrawal is a governance act with an evidence requirement (METHODOLOGY §8).
        # Re-deriving a retracted claim back into `verified` because its old edges still
        # satisfy a rule would let the ruleset silently reverse a human decision.
        return decide("retracted", "C0", "the claim has been retracted and is not re-derived")

    if support.verified and dissent.verified:
        return decide(
            "disputed",
            "C1",
            f"supporting evidence satisfies {support.rule} and contradicting evidence satisfies "
            f"{dissent.rule}",
        )
    if support.verified:
        return decide("verified", "C2", f"supporting evidence satisfies {support.rule}")
    if dissent.verified:
        return decide(
            "refuted",
            "C3",
            f"contradicting evidence satisfies {dissent.rule} and supporting evidence satisfies "
            "no rule",
        )
    if len(support.source_ids) > 1:
        return decide(
            "corroborated",
            "C4",
            f"{len(support.source_ids)} supporting documents, none satisfying a rule",
        )
    return decide("proposed", "C5", "no supporting evidence has satisfied a rule")
