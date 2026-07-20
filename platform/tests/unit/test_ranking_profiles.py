"""Weight profiles: completeness, exact summation, and agreement with the published table.

The weights are the published ranking methodology (README, "Governance"). Two things can go wrong
with them and both are silent: a profile that does not sum to 1.00 compresses or inflates every
score under it, and a profile that disagrees with ``docs/RANKING.md`` makes the published
explanation of the feed false. Both are asserted here.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest

from gitnews.ranking import profiles
from gitnews.ranking.profiles import (
    FEATURE_NAMES,
    GLOBAL_PROFILE,
    PROFILE_NAMES,
    PROFILES,
    UnknownProfile,
    is_profile,
    profile_for_topic,
    weights_for,
)
from gitnews.schemas import load_schema, validate_or_raise

# BUILD_PLAN 2.8, transcribed independently of profiles.py so the test is a second reading of the
# pinned contract rather than a copy of the implementation.
PINNED_GLOBAL = {
    "affected_population": 0.13,
    "institutional_consequence": 0.12,
    "security_consequence": 0.10,
    "geographic_scope": 0.09,
    "policy_significance": 0.10,
    "irreversibility": 0.08,
    "economic_consequence": 0.12,
    "scientific_significance": 0.07,
    "escalation_potential": 0.08,
    "novelty": 0.06,
    "persistence": 0.05,
}


def test_eleven_features_exactly() -> None:
    assert len(FEATURE_NAMES) == 11
    assert list(FEATURE_NAMES) == sorted(FEATURE_NAMES), "must match canonical JSON key order"


def test_nine_profiles_matching_the_published_enum() -> None:
    """One profile per member of ``RankingProfile``: global plus one per topic."""
    published = load_schema("common.defs.json")["$defs"]["RankingProfile"]["enum"]
    assert sorted(PROFILE_NAMES) == sorted(published)


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_every_profile_sums_to_exactly_one(profile: str) -> None:
    """Exact decimal equality, not ``pytest.approx``.

    A tolerance here would only prove the weights were authored nearly correctly, and "nearly
    1.00" is the failure mode the check exists to catch.
    """
    total = sum((Decimal(str(w)) for w in PROFILES[profile].values()), Decimal(0))
    assert total == Decimal("1.00")


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_every_profile_covers_all_eleven_features(profile: str) -> None:
    assert sorted(PROFILES[profile]) == sorted(FEATURE_NAMES)


@pytest.mark.parametrize("profile", PROFILE_NAMES)
def test_every_weight_is_a_valid_score(profile: str) -> None:
    """Weights are published as ``Score`` (0..1) inside every ranking artifact."""
    validate_or_raise(
        {
            "schema_version": "0.1.0",
            "generated_at": "2026-07-19T19:00:00Z",
            "build_id": "bld_01K0A2Z6RMTH7N4J9W8G5A2M8X",
            "data_status": "fixture",
            "profile": profile,
            "weights": weights_for(profile),
            "entries": [],
        },
        "ranking",
    )


def test_global_matches_the_pinned_contract() -> None:
    assert weights_for(GLOBAL_PROFILE) == pytest.approx(PINNED_GLOBAL)


def test_import_time_check_rejects_a_profile_that_does_not_sum_to_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guard is not decorative: break a weight and it must raise, not warn."""
    broken = {name: dict(table) for name, table in PROFILES.items()}
    broken["global"]["novelty"] = 0.07  # 1.01
    monkeypatch.setattr(profiles, "PROFILES", broken)
    with pytest.raises(ValueError, match="sum to 1.01"):
        profiles._verify_profiles()


def test_import_time_check_rejects_a_profile_missing_a_feature(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broken = {name: dict(table) for name, table in PROFILES.items()}
    del broken["science"]["novelty"]
    monkeypatch.setattr(profiles, "PROFILES", broken)
    with pytest.raises(ValueError, match="does not cover the eleven features"):
        profiles._verify_profiles()


def test_weights_for_returns_a_copy() -> None:
    """Mutating a returned table must not rewrite the published methodology in-process."""
    table = weights_for("science")
    table["novelty"] = 0.99
    assert weights_for("science")["novelty"] == 0.14


def test_weights_for_returns_declared_key_order() -> None:
    assert list(weights_for("climate")) == list(FEATURE_NAMES)


def test_unknown_profile_raises() -> None:
    with pytest.raises(UnknownProfile):
        weights_for("sports")


def test_profile_lookup_helpers() -> None:
    assert is_profile("security") is True
    assert is_profile("sports") is False
    assert profile_for_topic("science") == "science"
    assert profile_for_topic("sports") == GLOBAL_PROFILE
    # "global" is not a topic; an event tagged with it would still rank globally.
    assert profile_for_topic("global") == GLOBAL_PROFILE


# --------------------------------------------------------------------------------------
# Agreement with docs/RANKING.md
# --------------------------------------------------------------------------------------

_DOC_COLUMNS = (
    "global",
    "technology",
    "science",
    "business",
    "politics",
    "world",
    "security",
    "health",
    "climate",
)


def _published_table(repo_root: Path) -> dict[str, dict[str, float]]:
    """Parse the nine-column weight table out of ``docs/RANKING.md`` §8.

    Scoped to the section, because §3 has a table keyed by the same feature names and matching
    the first one found would silently compare weights against prose.
    """
    document = (repo_root / "docs" / "RANKING.md").read_text(encoding="utf-8")
    text = document.split("## 8. Topic profiles")[1].split("\n## ")[0]
    table: dict[str, dict[str, float]] = {profile: {} for profile in _DOC_COLUMNS}
    for feature in FEATURE_NAMES:
        match = re.search(rf"^\|\s*`{feature}`\s*\|(.+)\|\s*$", text, re.MULTILINE)
        assert match, f"{feature} has no row in the published weight table"
        cells = [cell.strip().strip("*") for cell in match.group(1).split("|")]
        assert len(cells) == len(_DOC_COLUMNS), f"{feature} row has {len(cells)} columns"
        for profile, cell in zip(_DOC_COLUMNS, cells, strict=True):
            table[profile][feature] = float(cell)
    return table


def test_code_matches_the_published_weight_table(repo_root: Path) -> None:
    """``docs/RANKING.md`` §8 is the consumer-visible statement of these numbers.

    If it and this module disagree, the repository publishes a false explanation of its own feed
    -- which is a worse failure than a wrong weight, because it is undetectable from outside.
    """
    published = _published_table(repo_root)
    for profile in _DOC_COLUMNS:
        assert weights_for(profile) == pytest.approx(published[profile]), profile
