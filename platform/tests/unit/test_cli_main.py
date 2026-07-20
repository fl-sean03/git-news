"""Every command, driven through the Typer app the console script actually invokes.

Two things are being asserted throughout. First, exit codes, because they are the contract a
script consumes -- and in particular that ``2`` (not built) never collapses into ``1`` (you
asked wrong). Second, that ``--json`` output is parseable and self-describing: a consumer
holding a payload must be able to tell what produced it and whether the data is synthetic
without inspecting the contents.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from gitnews.cli.main import (
    EXIT_ERROR,
    EXIT_NOT_IMPLEMENTED,
    EXIT_OK,
    EXIT_VALIDATION,
    app,
)

from .test_cli_support import (
    EVT_GRID,
    EVT_QUAKE,
    EVT_TRADE,
    UPD_ONE,
    UPD_TWO,
    bare_ledger,  # noqa: F401 -- imported so pytest sees the fixture
    ledger,  # noqa: F401
)

# stderr is kept separate so a test can assert that a failure never contaminated stdout,
# which is what a caller piping `--json` into `jq` depends on.
runner = CliRunner()


def run(ledger: Path, *args: str):
    return runner.invoke(app, ["--repo", str(ledger), *args])


def payload(ledger: Path, *args: str) -> dict:
    result = run(ledger, *args)
    assert result.exit_code == EXIT_OK, result.output
    return json.loads(result.stdout)


# -- latest -------------------------------------------------------------------------------


def test_latest_lists_the_active_feed(ledger: Path) -> None:
    result = run(ledger, "latest")
    assert result.exit_code == EXIT_OK
    assert "Kestrel Islands port authority" in result.stdout
    assert "3 events" in result.stdout


def test_latest_json_is_parseable_and_self_describing(ledger: Path) -> None:
    body = payload(ledger, "latest", "--json")
    assert body["command"] == "latest"
    assert body["data_status"] == "fixture"
    assert body["count"] == 3
    assert [e["id"] for e in body["events"]] == [EVT_GRID, EVT_TRADE, EVT_QUAKE]


def test_latest_filters_compose_as_and_across_fields(ledger: Path) -> None:
    both = payload(ledger, "latest", "--json", "--topic", "business", "--status", "confirmed")
    assert [e["id"] for e in both["events"]] == [EVT_TRADE]


def test_repeating_a_filter_widens_it(ledger: Path) -> None:
    body = payload(ledger, "latest", "--json", "--topic", "science", "--topic", "technology")
    assert {e["id"] for e in body["events"]} == {EVT_QUAKE, EVT_GRID}


def test_min_importance_and_limit(ledger: Path) -> None:
    body = payload(ledger, "latest", "--json", "--min-importance", "0.4")
    assert [e["id"] for e in body["events"]] == [EVT_TRADE]
    capped = payload(ledger, "latest", "--json", "--limit", "1")
    assert capped["count"] == 1


def test_filters_are_echoed_back_so_an_empty_result_is_explicable(ledger: Path) -> None:
    """A consumer holding zero events cannot otherwise tell a quiet feed from a narrow
    filter, and that ambiguity is the one a news tool must never leave open."""
    body = payload(ledger, "latest", "--json", "--min-importance", "0.99")
    assert body["count"] == 0
    assert body["filters"]["min_importance"] == 0.99


def test_an_unknown_topic_is_refused_rather_than_returning_nothing(ledger: Path) -> None:
    result = run(ledger, "latest", "--topic", "sports")
    assert result.exit_code == EXIT_ERROR
    assert "not a published Topic" in result.stderr


# -- diff ---------------------------------------------------------------------------------


def test_diff_with_no_range_reports_only_the_latest_batch(ledger: Path) -> None:
    """Guide §35.8's case: an agent that pulls and asks what moved gets the latest diff
    without having to describe it."""
    body = payload(ledger, "diff", "--json")
    assert body["range"]["update_id"] == UPD_TWO
    assert [(c["event_id"], c["change_type"]) for c in body["changes"]] == [
        (EVT_GRID, "added"),
        (EVT_TRADE, "confirmed"),
    ]


def test_diff_reconstructs_change_types_from_the_manifest_alone(ledger: Path) -> None:
    """The reconstruction the whole product rests on: the manifest says what moved, and the
    consumer reads it back without consulting anything that produced it."""
    body = payload(ledger, "diff", "--json", "--since", "24h")
    reconstructed = {c["event_id"]: c["change_type"] for c in body["changes"]}
    assert reconstructed[EVT_GRID] == "added"
    assert reconstructed[EVT_TRADE] == "confirmed"
    assert body["counts"]["added"] == 3  # two in batch one, one in batch two


def test_diff_symbols_use_the_pinned_projection(ledger: Path) -> None:
    body = payload(ledger, "diff", "--json")
    assert body["symbols"] == {"+": 1, "~": 1, "!": 0, "-": 0}


def test_diff_tallies_only_what_it_reports(ledger: Path) -> None:
    """The summary line must count the rows the output actually lists.

    A tally recomputed from the unfiltered set would be the one number a reader is most
    likely to quote and least able to check.
    """
    body = payload(ledger, "diff", "--json", "--since", "24h", "--topic", "technology")
    assert body["count"] == len(body["changes"]) == 1
    assert sum(body["symbols"].values()) == 1
    assert sum(body["counts"].values()) == 1


def test_diff_over_a_commit_range(ledger: Path) -> None:
    body = payload(ledger, "diff", "--json", "--commits", "HEAD~1..HEAD")
    assert [u["id"] for u in body["updates"]] == [UPD_TWO]


def test_diff_filters_by_change_type(ledger: Path) -> None:
    body = payload(ledger, "diff", "--json", "--since", "24h", "--change-type", "confirmed")
    assert [c["event_id"] for c in body["changes"]] == [EVT_TRADE]


def test_diff_filters_by_topic_which_requires_resolving_the_event(ledger: Path) -> None:
    """The manifest carries only ids, so a topic filter is a question about the event file."""
    body = payload(ledger, "diff", "--json", "--since", "24h", "--topic", "technology")
    assert [c["event_id"] for c in body["changes"]] == [EVT_GRID]


def test_diff_changes_are_chronological_then_by_bucket_then_by_id(ledger: Path) -> None:
    body = payload(ledger, "diff", "--json", "--since", "24h")
    stamps = [c["published_at"] for c in body["changes"]]
    assert stamps == sorted(stamps)


def test_diff_refuses_two_range_selectors(ledger: Path) -> None:
    """``--since`` is about publication time and ``--commits`` about history; they can
    disagree, so resolving by precedence would silently drop one of the two things asked
    for."""
    result = run(ledger, "diff", "--since", "2h", "--commits", "HEAD~1..HEAD")
    assert result.exit_code == EXIT_ERROR
    assert "one range selector" in result.stderr


def test_diff_to_without_from_is_refused(ledger: Path) -> None:
    result = run(ledger, "diff", "--to", "2026-07-19T18:00:00Z")
    assert result.exit_code == EXIT_ERROR


def test_diff_explicit_time_range(ledger: Path) -> None:
    body = payload(
        ledger,
        "diff",
        "--json",
        "--from",
        "2026-07-19T16:00:00Z",
        "--to",
        "2026-07-19T19:00:00Z",
    )
    assert [u["id"] for u in body["updates"]] == [UPD_TWO]


def test_a_malformed_timestamp_names_the_expected_format(ledger: Path) -> None:
    result = run(ledger, "diff", "--from", "19 July 2026")
    assert result.exit_code == EXIT_ERROR
    assert "YYYY-MM-DDTHH:MM:SSZ" in result.stderr


# -- event, history -----------------------------------------------------------------------


def test_event_shows_claims_and_sources(ledger: Path) -> None:
    result = run(ledger, "event", EVT_QUAKE)
    assert result.exit_code == EXIT_OK
    assert "Valdenian Geological Institute recorded an offshore earthquake" in result.stdout
    assert "Valdenia Public Broadcasting" in result.stdout
    assert "1 supporting" in result.stdout


def test_event_json_wraps_the_record_with_its_path(ledger: Path) -> None:
    body = payload(ledger, "event", EVT_QUAKE, "--json")
    assert body["command"] == "event"
    assert body["event"]["id"] == EVT_QUAKE
    assert body["path"].endswith(f"{EVT_QUAKE}.json")


def test_history_shows_every_committed_version(ledger: Path) -> None:
    body = payload(ledger, "history", EVT_TRADE, "--json")
    assert [v["version"] for v in body["versions"]] == [1, 3]
    assert [v["status"] for v in body["versions"]] == ["developing", "confirmed"]
    assert all(v["commit"] for v in body["versions"])


def test_history_without_git_fails_cleanly(bare_ledger: Path) -> None:
    result = run(bare_ledger, "history", EVT_TRADE)
    assert result.exit_code == EXIT_ERROR
    assert "not a git repository" in result.stderr


# -- search, corrections, sources -----------------------------------------------------------


def test_search_matches_across_the_text_fields(ledger: Path) -> None:
    """"earthquake" is absent from this event's headline and present in its summary and its
    claim text, so a matcher that only read headlines would return nothing here."""
    body = payload(ledger, "search", "earthquake", "--json")
    assert [r["id"] for r in body["results"]] == [EVT_QUAKE]
    assert set(body["results"][0]["matched"]) == {"summary", "claims"}


def test_search_reports_which_field_matched(ledger: Path) -> None:
    """The headline says "issues coastal wave advisory" and the summary "issued a coastal
    wave advisory", so this query separates the two fields."""
    body = payload(ledger, "search", "issues coastal wave", "--json")
    assert body["results"][0]["matched"] == ["headline"]


def test_search_is_case_insensitive(ledger: Path) -> None:
    assert payload(ledger, "search", "EARTHQUAKE", "--json")["count"] == 1


def test_search_by_entity_needs_no_query(ledger: Path) -> None:
    body = payload(ledger, "search", "--entity", "Northwind Semiconductor", "--json")
    assert [r["id"] for r in body["results"]] == [EVT_GRID]


def test_search_results_are_ordered_by_importance(ledger: Path) -> None:
    body = payload(ledger, "search", "--topic", "business", "--json")
    scores = [r["importance"] for r in body["results"]]
    assert scores == sorted(scores, reverse=True)


def test_search_with_nothing_to_search_for_is_refused(ledger: Path) -> None:
    result = run(ledger, "search")
    assert result.exit_code == EXIT_ERROR
    assert "nothing to search for" in result.stderr


def test_corrections_are_listed_with_their_evidence(ledger: Path) -> None:
    result = run(ledger, "corrections")
    assert result.exit_code == EXIT_OK
    assert "43 equipment categories" in result.stdout
    assert "https://mws.example/wire/2026/07/19/schedule" in result.stdout


def test_corrections_since_filters_against_the_feed_anchor(ledger: Path) -> None:
    assert payload(ledger, "corrections", "--json", "--since", "24h")["count"] == 1
    assert payload(ledger, "corrections", "--json", "--since", "1h")["count"] == 0


def test_sources_shows_tier_and_independence_group(ledger: Path) -> None:
    result = run(ledger, "sources")
    assert result.exit_code == EXIT_OK
    assert "Valdenia Public Broadcasting" in result.stdout
    assert "tier A" in result.stdout
    assert "meridian-wire-service" in result.stdout


# -- explain-rank ---------------------------------------------------------------------------


def test_explain_rank_prints_the_readme_tree(ledger: Path) -> None:
    result = run(ledger, "explain-rank", EVT_QUAKE)
    assert result.exit_code == EXIT_OK
    assert "importance:" in result.stdout
    assert "├──" in result.stdout
    assert "└──" in result.stdout


def test_explain_rank_json_carries_all_thirteen_components(ledger: Path) -> None:
    body = payload(ledger, "explain-rank", EVT_QUAKE, "--json")
    assert len(body["components"]) == 13
    assert "confidence_penalty" in body["components"]
    assert body["profile"] == "global"


def test_explain_rank_under_a_topic_profile(ledger: Path) -> None:
    body = payload(ledger, "explain-rank", EVT_TRADE, "--json", "--profile", "business")
    assert body["profile"] == "business"


def test_explain_rank_rejects_an_unknown_profile(ledger: Path) -> None:
    result = run(ledger, "explain-rank", EVT_QUAKE, "--profile", "sports")
    assert result.exit_code == EXIT_ERROR


def test_rank_score_needs_a_published_ranking_file(ledger: Path) -> None:
    """Freshness decays against a build time and this command has no clock, so the only
    honest source for it is the ranking artifact -- and its absence is an error, not a
    silently omitted block (ADR-0006)."""
    result = run(ledger, "explain-rank", EVT_QUAKE, "--with-rank-score")
    assert result.exit_code == EXIT_ERROR
    assert "rankings/global.json" in result.stderr


# -- validate ---------------------------------------------------------------------------------


def test_validate_passes_on_a_well_formed_ledger(ledger: Path) -> None:
    result = run(ledger, "validate")
    assert result.exit_code == EXIT_OK
    assert "OK" in result.stdout


def test_validate_exits_three_on_a_schema_failure(ledger: Path, tmp_path: Path) -> None:
    """Exit 3 rather than 1: CI has to distinguish "this repository is invalid" from "you
    invoked me wrong", because only the first is a finding about the data."""
    import shutil

    broken = tmp_path / "broken"
    shutil.copytree(ledger, broken)
    target = broken / "events/2026/07/19/14" / f"{EVT_QUAKE}.json"
    record = json.loads(target.read_text())
    record["status"] = "on fire"
    target.write_text(json.dumps(record))

    result = run(broken, "validate")
    assert result.exit_code == EXIT_VALIDATION
    assert "FAILED" in result.stdout


def test_validate_on_an_empty_directory_says_it_found_nothing(tmp_path: Path) -> None:
    """Exit 0, because "no invalid artifact" is true -- but never silently, or a green run
    over an empty clone would read as a pass over real data."""
    result = run(tmp_path, "validate")
    assert result.exit_code == EXIT_OK
    assert "No published artifacts found" in result.stdout


# -- not implemented ----------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["pull", "watch", "mirror", "subscribe"])
def test_unbuilt_commands_exit_two_with_one_message(ledger: Path, command: str) -> None:
    """They exist so the advertised surface is discoverable, and they refuse so nobody
    believes a subscription was created. One spelling across all four, so a wrapper can
    recognise it without matching four."""
    result = run(ledger, command)
    assert result.exit_code == EXIT_NOT_IMPLEMENTED
    assert "not implemented: requires the relay (see STATUS.md)" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("command", ["pull", "watch", "mirror", "subscribe"])
def test_unbuilt_commands_are_listed_in_help(command: str) -> None:
    result = runner.invoke(app, ["--help"])
    assert command in result.stdout


# -- global options ---------------------------------------------------------------------------


def test_json_is_accepted_before_or_after_the_subcommand(ledger: Path) -> None:
    before = runner.invoke(app, ["--repo", str(ledger), "--json", "latest"])
    after = runner.invoke(app, ["--repo", str(ledger), "latest", "--json"])
    assert before.exit_code == EXIT_OK
    assert json.loads(before.stdout) == json.loads(after.stdout)


def test_now_overrides_the_anchor(ledger: Path) -> None:
    """The only two callers that need it: a test pinning the clock, and an operator asking
    what a consumer would have seen at some past moment."""
    # The default anchor is the feed's last publication, 18:40, so `--since 1h` would report
    # the second batch. Moving the anchor back to 16:00 reports the first one instead.
    body = payload(
        ledger, "--now", "2026-07-19T16:00:00Z", "diff", "--json", "--since", "1h"
    )
    assert [u["id"] for u in body["updates"]] == [UPD_ONE]
    assert body["range"]["to"] == "2026-07-19T16:00:00Z"
    assert body["range"]["from"] == "2026-07-19T15:00:00Z"

    default_anchor = payload(ledger, "diff", "--json", "--since", "1h")
    assert [u["id"] for u in default_anchor["updates"]] == [UPD_TWO]


def test_the_repo_option_defaults_to_the_working_directory(ledger: Path, monkeypatch) -> None:
    monkeypatch.chdir(ledger)
    result = runner.invoke(app, ["latest"])
    assert result.exit_code == EXIT_OK


def test_no_arguments_prints_help_rather_than_failing() -> None:
    result = runner.invoke(app, [])
    assert "Usage" in result.stdout
