"""Score breakdowns: what ``gitnews explain-rank`` prints, and what a ranking entry publishes.

README line 501: *"Every ranked event includes a score breakdown."* The point of publishing one is
that a reader can disagree with a specific number instead of with the result, and can check the
arithmetic instead of trusting it. That imposes two obligations this module has to meet:

**Every contribution is shown, not just the interesting ones.** All thirteen rows -- eleven
weighted features and both penalties -- appear in ``components``, including rows that contributed
zero. A breakdown that silently dropped its small rows would not sum to anything.

**The rows reconstruct importance.** :meth:`Explanation.exact_total` is asserted equal to the
value ``importance`` clamps, at construction. Note *exact* total: the rows are also published
quantized to three decimals, and thirteen independent roundings do not in general re-sum to a
number that was itself rounded once. RANKING.md §10 shows the gap in its own worked example --
exact sum 0.5997 → published 0.6, while its thirteen published rows sum to 0.601. That residual is
bounded by ``13 × 0.0005 = 0.0065`` and is a property of publishing rounded numbers, not an error;
:meth:`Explanation.published_total` exposes it so a consumer can measure rather than discover it.

The tree format is the README's (lines 506-514), made precise by RANKING.md §10 -- same box-drawing
characters and header, with each row showing ``feature × weight = contribution`` rather than the
bare feature value the README sketches. The README's own sketch does not add up (its five listed
values sum to 4.52 against an importance of 0.93, because it prints features where it means
contributions), so the sketch is followed in appearance and RANKING.md in arithmetic.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from gitnews.core import clamp, score, sorted_records
from gitnews.ranking.features import duplication_ratio
from gitnews.ranking.profiles import GLOBAL_PROFILE, weights_for
from gitnews.ranking.score import (
    FRESHNESS_HALF_LIFE_HOURS,
    RANK_FRESHNESS_FLOOR,
    RANK_FRESHNESS_SPAN,
    exact_total,
    feature_vector,
    importance,
    penalty_terms,
    weighted_terms,
)
from gitnews.ranking.score import rank_score as compute_rank_score

__all__ = [
    "COMPONENT_NAMES",
    "Contribution",
    "Explanation",
    "explain",
    "render_tree",
]

Event = Mapping[str, Any]

#: The thirteen required keys of a ranking entry's ``components``, sorted -- eleven weighted
#: features plus both penalties. Sorted so the tuple matches canonical JSON key order.
COMPONENT_NAMES: Final[tuple[str, ...]] = (
    "affected_population",
    "confidence_penalty",
    "duplication_penalty",
    "economic_consequence",
    "escalation_potential",
    "geographic_scope",
    "institutional_consequence",
    "irreversibility",
    "novelty",
    "persistence",
    "policy_significance",
    "scientific_significance",
    "security_consequence",
)

#: Upper bound on ``|published_total − importance|``: thirteen rows, each rounded by at most half
#: a quantization step. Stated as a constant so a test asserts a derived bound rather than a
#: magic number someone later "fixes" by widening it.
PUBLISHED_TOTAL_TOLERANCE: Final = 13 * 0.0005


@dataclass(frozen=True, slots=True)
class Contribution:
    """One signed row of a breakdown.

    ``exact`` and ``value`` are both kept because they answer different questions. ``exact`` is
    what importance was actually computed from; ``value`` is what gets published and printed.
    Storing only the published number would make the breakdown unable to reconstruct the score it
    explains; storing only the exact one would let a renderer round differently from the
    publisher.
    """

    #: Key in ``components``. Also the sort tiebreaker, so ordering is total.
    key: str
    #: Rendered label -- the key with underscores replaced, per README lines 507-514.
    label: str
    #: Feature value in [0, 1] for a feature row; ``None`` for a penalty row.
    feature: float | None
    #: Profile weight for a feature row; ``None`` for a penalty row.
    weight: float | None
    #: The quantity a penalty was computed from -- ``confidence`` or ``duplication_ratio``.
    #: ``None`` for a feature row. Printed rather than the penalty's own coefficient, because
    #: the coefficient is fixed and the input is what varies between events.
    penalty_input: float | None
    #: Unquantized contribution.
    exact: Decimal
    #: Published contribution, 3 decimals.
    value: float

    @property
    def is_penalty(self) -> bool:
        return self.penalty_input is not None


@dataclass(frozen=True, slots=True)
class Explanation:
    """A complete, checkable account of one event's importance under one profile."""

    event_id: str
    profile: str
    importance: float
    #: Feature rows, ordered by published contribution descending then key ascending
    #: (DATA_MODEL §20). Ordered by the *published* value rather than the exact one so the
    #: ordering is verifiable from the printed numbers; the key tiebreak keeps it total.
    features: tuple[Contribution, ...]
    #: Penalty rows in fixed published order: confidence, then duplication.
    penalties: tuple[Contribution, ...]

    @property
    def rows(self) -> tuple[Contribution, ...]:
        """Every row, in render order: features by contribution, then the two penalties."""
        return self.features + self.penalties

    @property
    def exact_total(self) -> Decimal:
        """Unquantized sum of every row. Clamps to :attr:`importance`, by construction."""
        return sum((row.exact for row in self.rows), Decimal(0))

    @property
    def published_total(self) -> float:
        """Sum of the rows *as published*.

        Approximates :attr:`exact_total` -- the **pre-clamp** number -- to within
        :data:`PUBLISHED_TOTAL_TOLERANCE`. Two reasons it is not simply :attr:`importance`:

        - thirteen independent roundings do not re-sum to a number rounded once; and
        - ``importance`` is clamped, so for an event whose weighted terms are outweighed by its
          penalties the rows sum to a negative number while the published importance is 0.

        ``ranking.schema.json`` says ``components`` "sums to the event's importance **before**
        clamping", which is this value. A consumer verifying a ranking file should compare against
        the bound, and should clamp before comparing to the published importance.
        """
        return score(sum(Decimal(str(row.value)) for row in self.rows))

    def components(self) -> dict[str, float]:
        """The thirteen-key ``components`` object for a ranking entry.

        Built in :data:`COMPONENT_NAMES` order so canonical JSON has nothing to reorder.
        """
        by_key = {row.key: row.value for row in self.rows}
        return {name: by_key[name] for name in COMPONENT_NAMES}

    def render_tree(
        self,
        *,
        freshness: float | None = None,
        rank_score: float | None = None,
        age_hours: float | None = None,
    ) -> str:
        """Render the README's breakdown tree.

        The importance block alone by default. Passing ``freshness`` appends the second block from
        RANKING.md §10 -- and only then, because freshness does not exist without a build time and
        printing it unconditionally would imply the event carries it (ADR-0006).
        """
        return render_tree(
            self, freshness=freshness, rank_score=rank_score, age_hours=age_hours
        )


def _label(key: str) -> str:
    return key.replace("_", " ")


def explain(event: Event, profile: str = GLOBAL_PROFILE) -> Explanation:
    """Break ``event``'s importance under ``profile`` into thirteen signed contributions.

    Reuses :func:`~gitnews.ranking.score.weighted_terms` and
    :func:`~gitnews.ranking.score.penalty_terms` rather than recomputing, so the explanation is
    the same arithmetic that produced the score and not a second implementation that agrees until
    it does not.
    """
    weights = weights_for(profile)
    vector = feature_vector(event)

    feature_rows = [
        Contribution(
            key=key,
            label=_label(key),
            feature=vector[key],
            weight=weights[key],
            penalty_input=None,
            exact=exact,
            value=score(exact),
        )
        for key, exact in weighted_terms(event, profile)
    ]

    penalty_inputs = {
        "confidence_penalty": clamp(float(event.get("confidence", 0.0))),
        "duplication_penalty": duplication_ratio(event),
    }
    penalty_rows = [
        Contribution(
            key=key,
            label=_label(key),
            feature=None,
            weight=None,
            penalty_input=penalty_inputs[key],
            exact=exact,
            value=score(exact),
        )
        for key, exact in penalty_terms(event)
    ]

    explanation = Explanation(
        event_id=str(event.get("id", "")),
        profile=profile,
        importance=importance(event, profile),
        # Descending contribution, then key ascending. sorted_records rather than sorted() so an
        # audit can grep for every published ordering in one pass.
        features=tuple(sorted_records(feature_rows, key=lambda r: (-r.value, r.key))),
        penalties=tuple(penalty_rows),
    )
    _verify(explanation, event, profile)
    return explanation


def _verify(explanation: Explanation, event: Event, profile: str) -> None:
    """Assert the breakdown reconstructs the score it explains.

    Explicit ``raise`` rather than ``assert``: stripped under ``python -O``, this check would
    disappear from exactly the runs that publish. A breakdown that does not sum to its importance
    is a published lie about a number the README says can be verified, so it must fail loudly in
    every configuration.
    """
    if len(explanation.rows) != len(COMPONENT_NAMES):
        raise ValueError(
            f"breakdown for {explanation.event_id!r} has {len(explanation.rows)} rows, "
            f"expected {len(COMPONENT_NAMES)}"
        )
    total = explanation.exact_total
    expected = exact_total(event, profile)
    if total != expected:
        raise ValueError(
            f"breakdown for {explanation.event_id!r} sums to {total}, "
            f"but importance was computed from {expected}"
        )
    if clamp(total) != explanation.importance:
        raise ValueError(
            f"breakdown for {explanation.event_id!r} clamps to {clamp(total)}, "
            f"but published importance is {explanation.importance}"
        )


# --------------------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------------------

_BRANCH: Final = "├──"
_LAST: Final = "└──"
_TIMES: Final = "×"  # MULTIPLICATION SIGN, as published in RANKING.md §10.


def _num(value: float) -> str:
    """Published-score text: three decimals with trailing zeros stripped.

    ``0.600`` and ``0.6`` are the same JSON number and the ledger emits the shorter form
    (DATA_MODEL §19); the tree matches, so a value read off a ranking file and a value read off an
    explain tree are the same string.
    """
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "0"


def _expression(row: Contribution) -> str:
    """The middle column: ``feature × weight`` for a feature, the bare input for a penalty.

    Penalties print their input rather than their coefficient because the coefficients are fixed
    and published in RANKING.md §5, while ``confidence`` and ``duplication_ratio`` are what
    actually differ between two events sitting next to each other in a feed.
    """
    if row.is_penalty:
        return f"{row.penalty_input:.2f}"
    return f"{row.feature:.2f} {_TIMES} {row.weight:.2f}"


def render_tree(
    explanation: Explanation,
    *,
    freshness: float | None = None,
    rank_score: float | None = None,
    age_hours: float | None = None,
) -> str:
    """Render a breakdown as the README's box-drawing tree.

    Column widths are computed from the rows actually present rather than hard-coded, so the
    output stays aligned if a future schema version adds a feature. With the current thirteen
    rows the widths come out as RANKING.md §10 publishes them.

    Returned without a trailing newline: the caller decides whether this is a CLI line, a Markdown
    fence, or an embedded block.
    """
    rows = explanation.rows
    label_width = max(len(row.label) for row in rows)
    expr_width = max(len(_expression(row)) for row in rows)

    lines = [f"importance: {_num(explanation.importance)}"]
    for index, row in enumerate(rows):
        stem = _LAST if index == len(rows) - 1 else _BRANCH
        lines.append(
            f"{stem} {row.label.ljust(label_width)}  "
            f"{_expression(row).ljust(expr_width)} = {row.value:+.3f}"
        )

    if freshness is None:
        return "\n".join(lines)

    lines.append("")
    lines.extend(
        _rank_score_block(
            importance_value=explanation.importance,
            freshness=freshness,
            rank_score=rank_score,
            age_hours=age_hours,
        )
    )
    return "\n".join(lines)


def _rank_score_block(
    *,
    importance_value: float,
    freshness: float,
    rank_score: float | None,
    age_hours: float | None,
) -> Sequence[str]:
    """The second block of RANKING.md §10: how importance and freshness combine.

    ``rank_score`` is recomputed when not supplied, from the published importance and freshness,
    so the printed arithmetic and the printed answer cannot disagree.
    """
    value = compute_rank_score(importance_value, freshness) if rank_score is None else rank_score

    decay = "" if age_hours is None else f"2^(-{_num(age_hours)}/{_num(FRESHNESS_HALF_LIFE_HOURS)})"
    combination = (
        f"{_num(importance_value)} {_TIMES} ({_num(float(RANK_FRESHNESS_FLOOR))} + "
        f"{_num(float(RANK_FRESHNESS_SPAN))} {_TIMES} {_num(freshness)})"
    )

    entries = [
        ("importance", "", _num(importance_value)),
        ("freshness", decay, _num(freshness)),
        ("rank_score", combination, _num(value)),
    ]
    name_width = max(len(name) for name, _, _ in entries)
    heads = [f"{name.ljust(name_width)}  {expr}" for name, expr, _ in entries]
    head_width = max(len(head) for head in heads)

    lines = [f"rank_score: {_num(value)}"]
    for index, (head, (_, _, printed)) in enumerate(zip(heads, entries, strict=True)):
        stem = _LAST if index == len(entries) - 1 else _BRANCH
        lines.append(f"{stem} {head.ljust(head_width)}  {printed}")
    return lines
