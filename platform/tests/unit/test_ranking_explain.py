"""Score breakdowns: completeness, reconstruction, ordering, and the printed tree.

The README says a consumer can verify a ranking's arithmetic rather than trust it (line 501, and
``ranking.schema.json``: *"a consumer can recompute every rank_score in it from the events
alone"*). That is only true if the breakdown actually reconstructs the score, so that is what
these tests check -- including on the printed output, not just the structured object.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from gitnews.core import clamp
from gitnews.ranking.explain import (
    COMPONENT_NAMES,
    PUBLISHED_TOTAL_TOLERANCE,
    Explanation,
    _verify,
    explain,
)
from gitnews.ranking.profiles import PROFILE_NAMES
from gitnews.ranking.score import importance
from gitnews.schemas import validate_or_raise

EVENT_ID = "evt_01K0A2Z6RMTH7N4J9W8G5A2M1P"

# The event from docs/RANKING.md §10, transcribed from the published hints block (DATA_MODEL §5.3).
WORKED_EXAMPLE: dict[str, Any] = {
    "id": EVENT_ID,
    "confidence": 0.91,
    "ranking_hints": {
        "affected_population": 0.62,
        "economic_consequence": 0.88,
        "institutional_consequence": 0.91,
        "security_consequence": 0.4,
        "policy_significance": 0.86,
        "geographic_scope": 0.55,
        "irreversibility": 0.35,
        "escalation_potential": 0.45,
        "scientific_significance": 0.1,
        "novelty": 0.78,
        "persistence": 0.6,
        "duplication_ratio": 0.2,
    },
}


def make_event(**overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "id": EVENT_ID,
        "version": 2,
        "status": "confirmed",
        "confidence": 0.85,
        "first_seen": "2026-07-19T12:00:00Z",
        "last_updated": "2026-07-19T15:00:00Z",
        "topics": ["world", "security"],
        "locations": ["XA", "XB"],
        "entities": [
            {"id": "org-kpa", "name": "Kestrel Port Authority", "type": "organization"}
        ],
        "claims": [{"id": "clm_1", "claim_type": "occurrence", "core": True}],
        "sources": [
            {"id": "src_1", "source_type": "official_primary",
             "independence_group": "kestrel-chronicle"},
            {"id": "src_2", "source_type": "primary_reporting",
             "independence_group": "meridian-wire-service"},
        ],
    }
    event.update(overrides)
    return event


SAMPLE_EVENTS = [
    WORKED_EXAMPLE,
    make_event(),
    make_event(confidence=0.0, status="signal", version=1),
    make_event(confidence=1.0, status="resolved", version=12,
               last_updated="2026-08-19T15:00:00Z"),
    make_event(topics=["science"], locations=[], claims=[], entities=[]),
    make_event(sources=[{"id": "src_1", "source_type": "aggregation",
                         "independence_group": "openwire-aggregator"},
                        {"id": "src_2", "source_type": "aggregation",
                         "independence_group": "openwire-aggregator"}]),
    {"id": EVENT_ID},
]


# --------------------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------------------


def test_breakdown_has_thirteen_rows_covering_the_schema_keys() -> None:
    breakdown = explain(make_event())
    assert len(breakdown.rows) == 13
    assert len(breakdown.features) == 11
    assert len(breakdown.penalties) == 2
    assert sorted(row.key for row in breakdown.rows) == sorted(COMPONENT_NAMES)


def test_components_object_matches_the_published_schema() -> None:
    """Validated as part of a whole ranking document, since ``components`` has no root schema."""
    breakdown = explain(make_event())
    validate_or_raise(
        {
            "schema_version": "0.1.0",
            "generated_at": "2026-07-19T19:00:00Z",
            "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2M8X",
            "data_status": "fixture",
            "profile": "global",
            "weights": {name: 1 / 11 for name in COMPONENT_NAMES if "penalty" not in name},
            "entries": [
                {
                    "event_id": EVENT_ID,
                    "rank": 1,
                    "rank_score": 0.5,
                    "importance": breakdown.importance,
                    "freshness": 0.9,
                    "confidence": 0.85,
                    "headline": "Kestrel Port Authority suspends night operations",
                    "path": f"events/2026/07/19/12/{EVENT_ID}.json",
                    "components": breakdown.components(),
                }
            ],
        },
        "ranking",
    )


def test_components_keys_are_in_declared_order() -> None:
    assert list(explain(make_event()).components()) == list(COMPONENT_NAMES)


def test_penalty_rows_are_negative_and_feature_rows_are_not() -> None:
    breakdown = explain(make_event(confidence=0.5))
    assert all(row.value <= 0 for row in breakdown.penalties)
    assert all(row.value >= 0 for row in breakdown.features)


def test_penalty_rows_carry_their_input_not_their_coefficient() -> None:
    """The tree prints ``confidence``, not ``0.10`` (RANKING.md §10)."""
    breakdown = explain(make_event(confidence=0.91, ranking_hints={"duplication_ratio": 0.2}))
    inputs = {row.key: row.penalty_input for row in breakdown.penalties}
    assert inputs == {"confidence_penalty": 0.91, "duplication_penalty": 0.2}


# --------------------------------------------------------------------------------------
# Reconstruction -- the contributions must sum to importance
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("event", SAMPLE_EVENTS, ids=range(len(SAMPLE_EVENTS)))
@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_contributions_sum_exactly_to_importance(event: dict[str, Any], profile: str) -> None:
    """The strong form: unquantized rows re-sum to the number importance clamps."""
    breakdown = explain(event, profile)
    assert clamp(breakdown.exact_total) == breakdown.importance
    assert breakdown.importance == importance(event, profile)


@pytest.mark.parametrize("event", SAMPLE_EVENTS, ids=range(len(SAMPLE_EVENTS)))
def test_published_rows_sum_to_the_preclamp_total_within_the_quantization_bound(
    event: dict[str, Any],
) -> None:
    """The weak form, which is all thirteen independently rounded numbers can give.

    Compared against the **pre-clamp** total, which is what ``ranking.schema.json`` says
    ``components`` sums to. Thirteen roundings of at most half a step each; the residual is a
    property of publishing rounded values, not an error. RANKING.md §10 exhibits it: exact 0.5997
    published as 0.6, while its own thirteen published rows sum to 0.601.
    """
    breakdown = explain(event)
    exact = float(breakdown.exact_total)
    assert abs(breakdown.published_total - exact) <= PUBLISHED_TOTAL_TOLERANCE
    # Clamping is 1-Lipschitz, so the bound survives it.
    assert abs(clamp(breakdown.published_total) - breakdown.importance) <= (
        PUBLISHED_TOTAL_TOLERANCE
    )


def test_a_fully_penalised_event_clamps_to_zero_rather_than_going_negative() -> None:
    """The one case where the rows legitimately do not sum to the published importance.

    Penalties can outweigh the weighted terms; ``importance`` is clamped at 0 and the breakdown
    still publishes the negative rows, because hiding them would make the 0 unexplainable.
    """
    breakdown = explain({"id": EVENT_ID})
    assert breakdown.importance == 0.0
    assert breakdown.published_total < 0
    assert breakdown.exact_total < 0


def test_the_verifier_rejects_a_tampered_breakdown() -> None:
    """``_verify`` must be load-bearing, not decorative."""
    breakdown = explain(make_event())
    broken = Explanation(
        event_id=breakdown.event_id,
        profile=breakdown.profile,
        importance=breakdown.importance,
        features=breakdown.features[:-1],
        penalties=breakdown.penalties,
    )
    with pytest.raises(ValueError, match="12 rows"):
        _verify(broken, make_event(), "global")


# --------------------------------------------------------------------------------------
# Ordering
# --------------------------------------------------------------------------------------


def test_feature_rows_are_ordered_by_contribution_then_name() -> None:
    """DATA_MODEL §20: weighted contribution desc, then feature name asc. Total, no ties."""
    breakdown = explain(make_event())
    keys = [(-row.value, row.key) for row in breakdown.features]
    assert keys == sorted(keys)


def test_ties_are_broken_by_name_so_ordering_is_total() -> None:
    """A flat feature vector makes several contributions equal; order must still be defined."""
    flat = make_event(ranking_hints={name: 0.5 for name in COMPONENT_NAMES if "penalty" not in name})
    first = [row.key for row in explain(flat).features]
    second = [row.key for row in explain(dict(reversed(list(flat.items())))).features]
    assert first == second
    ties = [row.key for row in explain(flat).features if row.value == 0.06]
    assert ties == sorted(ties)


def test_penalties_follow_the_features_in_published_order() -> None:
    breakdown = explain(make_event())
    assert [row.key for row in breakdown.penalties] == [
        "confidence_penalty",
        "duplication_penalty",
    ]
    assert breakdown.rows[-2:] == breakdown.penalties


# --------------------------------------------------------------------------------------
# The printed tree
# --------------------------------------------------------------------------------------

_ROW_RE = re.compile(r"^[├└]── .+ = ([+-]\d\.\d{3})$")


def _printed_values(tree: str) -> list[Decimal]:
    values = []
    for line in tree.splitlines():
        match = _ROW_RE.match(line)
        if match:
            values.append(Decimal(match.group(1)))
    return values


@pytest.mark.parametrize("event", SAMPLE_EVENTS, ids=range(len(SAMPLE_EVENTS)))
def test_the_printed_tree_adds_up(event: dict[str, Any]) -> None:
    """Sum the numbers a reader can actually see, and check they land on the header.

    Two assertions, because a rounded breakdown supports two different claims: the printed rows
    sum to exactly what the object says they sum to (no rendering drift), and that sum lands on
    the printed importance within the quantization bound.
    """
    breakdown = explain(event)
    tree = breakdown.render_tree()
    printed = _printed_values(tree)

    assert len(printed) == 13
    assert sum(printed) == Decimal(str(breakdown.published_total))

    header = Decimal(tree.splitlines()[0].removeprefix("importance: "))
    assert header == Decimal(str(breakdown.importance))
    # The header is the clamped value, so clamp the printed sum before comparing.
    clamped = min(max(sum(printed), Decimal(0)), Decimal(1))
    assert abs(clamped - header) <= Decimal(str(PUBLISHED_TOTAL_TOLERANCE))


def test_tree_uses_the_readme_box_drawing_characters() -> None:
    lines = explain(make_event()).render_tree().splitlines()
    assert lines[0].startswith("importance: ")
    assert all(line.startswith("├── ") for line in lines[1:-1])
    assert lines[-1].startswith("└── ")


def test_tree_columns_are_aligned() -> None:
    body = explain(make_event()).render_tree().splitlines()[1:]
    positions = {line.index(" = ") for line in body}
    assert len(positions) == 1, "the '=' column must line up on every row"


def test_freshness_is_absent_from_the_tree_unless_asked_for() -> None:
    """ADR-0006: freshness does not exist without a build time and must not be implied."""
    tree = explain(make_event()).render_tree()
    assert "freshness" not in tree
    assert "rank_score" not in tree


def test_rank_score_block_is_appended_when_freshness_is_supplied() -> None:
    tree = explain(make_event()).render_tree(freshness=0.935, age_hours=3.5)
    assert "\nrank_score: " in tree
    assert "2^(-3.5/36)" in tree


def test_rank_score_block_recomputes_rather_than_trusting_its_caller() -> None:
    """The printed arithmetic and the printed answer cannot be allowed to disagree."""
    breakdown = explain(WORKED_EXAMPLE)
    tree = breakdown.render_tree(freshness=0.935, age_hours=3.5)
    assert tree.splitlines()[-1].endswith("  0.584")
    assert "rank_score: 0.584" in tree


def test_tree_reproduces_the_published_worked_example(repo_root: Path) -> None:
    """Byte-for-byte against ``docs/RANKING.md`` §10.

    The strongest single check in this module: it pins the format, the arithmetic, the row
    ordering, the column widths and the number formatting simultaneously, against the document a
    consumer is told to read.
    """
    published = (repo_root / "docs" / "RANKING.md").read_text(encoding="utf-8")
    block = published.split("```bash\ngitnews explain-rank")[1].split("```text\n")[1]
    expected = block.split("\n```")[0]

    rendered = explain(WORKED_EXAMPLE).render_tree(freshness=0.935, age_hours=3.5)
    assert rendered == expected


def test_worked_example_arithmetic_matches_the_document(repo_root: Path) -> None:
    """RANKING.md §10 states the exact sum before quantization; reproduce it."""
    breakdown = explain(WORKED_EXAMPLE)
    assert breakdown.exact_total == Decimal("0.5997")
    assert breakdown.importance == 0.6
    assert breakdown.published_total == 0.601  # the documented rounding residual
